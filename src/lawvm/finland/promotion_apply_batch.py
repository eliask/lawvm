"""FI-local total accounting over one closed promotion apply subject.

This finalizer proves only that the supplied promotion-lane terminal records
account for an exact execution subject and form one independently checked IR
state chain.  It emits no transition account, atomic-commit proof, replay
permit, or mutation authority.  A closed batch carries one
account-local occupancy-proof record for each compatible assessed member, but
the batch itself does not prove the category complete; the neutral preflight
owns that exact-denominator check.
"""

from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, TypeAlias, cast

from lawvm.core.filter_result import FilterResult
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_accounting import mutation_event_outcome_family
from lawvm.core.mutation_boundary_proof import (
    build_per_op_transition_boundary_proof,
)
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    SlotState,
    validate_transition,
)
from lawvm.core.mutation_events import (
    DeclaredMutationAllowance,
    MutationEvent,
    mutation_event_touched_paths,
    validate_mutation_event_allowances,
    validate_mutation_event_paths,
)
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.promotion_chain_carriers.commitments import (
    TransitionContextDescriptorV2,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.promotion_chain_carriers.transition_account import (
    AcceptedAccountItem,
    AuthorizedNoOpDisposition,
    ClosedOperationSubjectRecord,
    MutationBoundaryProofAccountRecord,
    ObservedWriteAuditAccountRecord,
    OccupancyProofRecord,
    ResolverBindingAccountRecord,
    WriteReceiptAccountRecord,
    _TransitionAccountRC0,
    _validate_legal_address,
    capture_finding_account_projection,
    capture_resolver_binding_account_record,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalLandedEvidence,
    AccountLocalMutationBoundaryEvidence,
    AccountLocalResolverEvidence,
    AccountLocalSubjectPopulation,
    CoreTransitionAccountChecksPassed,
    LandedWriteValidationFrame,
    MutationBoundaryValidationFrame,
    TransitionAccountPreflightRejection,
    TransitionAccountPreflightRejectionCode,
    TransitionAccountPreflightResult,
    TransitionAccountValidationResultRC0,
    TransitionAccountValidationStatusRC0,
    TransitionSelectionCoordinates,
    occupancy_slot_identity_for_resolver_path,
    preflight_transition_account_inputs,
    validate_transition_account_rc0,
)
from lawvm.core.promotion_chain_carriers.types import ProofCheckStatus
from lawvm.core.stage_result import CoverageCertificate
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.totalization import FailureClass, NoopIdempotent
from lawvm.core.write_receipt import (
    WriteReceipt,
    _paths_consistent_under_prefix,
    receipt_address_string,
)
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
    _resolve_canonical_receipt_path,
    fi_mutation_boundary_strip_prefix_for_ir_diff,
)
from lawvm.finland.apply_policy import (
    FiOccupancyPolicyEvaluationDisposition,
    evaluate_fi_occupancy_policy,
    observe_fi_section_occupancy,
)
from lawvm.finland.execution_subject_adapter import (
    FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX,
    fi_composite_operation_projection,
    fi_composite_operation_projection_for_resolved_op,
    extract_closed_executable_operation,
)
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    FiClaimActionFamily,
    reconcile_action_family,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiAppliedOperationValidationFrame,
    FiIdempotentNoWriteObserved,
    FiMigrationEventRecord,
    FiMigrationWitnessDisposition,
    FiMigrationWitnessRecord,
    FiOccurrenceProjectionSource,
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalResidual,
    FiPromotionApplyTerminalStatus,
    _execution_contract_hash,
    observe_fi_idempotent_no_write,
)
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentStatus,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyNotApplicableReason,
    FiPreApplyOccupancyUnresolved,
    FiRepealTargetAbsentIdempotentProposition,
    FiResolverLegalPathEquivalenceWitness,
    build_fi_repeal_target_absent_idempotent_proposition,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.totalization_table import FI_TOTALIZATION_TABLE
from lawvm.substrate.canonical_json import nfc

if TYPE_CHECKING:
    from lawvm.finland.operation_account_qualification import (
        FiOperationAccountQualificationReport,
    )
    from lawvm.finland.operation_outcome_qualification import (
        FiOperationOutcomeQualificationReport,
    )
    from lawvm.finland.promotion_dependency import FiPromotionDependencyEvidence

_COVERAGE_UNIT = "account_local_execution_subject_members"
_MAX_BATCH_MEMBERS = 100_000
FI_TRANSITION_ACCOUNT_SINGLETON_AUTHORIZED_NOOP_PROFILE_RC0 = (
    "lawvm.finland.transition_account_validation."
    "singleton_repeal_target_absent_authorized_noop.rc0"
)

def _equal_outside_exact_replaced_pair(
    before: IRNode,
    after: IRNode,
    *,
    exempt_before: IRNode,
    exempt_after: IRNode,
) -> tuple[bool, int]:
    """Independently compare full trees while exempting one exact node pair."""

    if before is exempt_before and after is exempt_after:
        return True, 1
    if (
        before.kind != after.kind
        or before.label != after.label
        or before.text != after.text
        or before.attrs != after.attrs
        or len(before.children) != len(after.children)
    ):
        return False, 0
    seen = 0
    for before_child, after_child in zip(
        before.children,
        after.children,
        strict=True,
    ):
        equal, child_seen = _equal_outside_exact_replaced_pair(
            before_child,
            after_child,
            exempt_before=exempt_before,
            exempt_after=exempt_after,
        )
        if not equal:
            return False, 0
        seen += child_seen
    return True, seen


class FiPromotionBatchDisposition(StrEnum):
    CLOSED = "closed"
    INCOMPLETE = "incomplete"
    REJECTED = "rejected"


class FiPromotionBatchIncompleteReason(StrEnum):
    MEMBER_TERMINAL_MISSING = "member_terminal_missing"
    TERMINAL_RESIDUAL_PRESENT = "terminal_residual_present"
    TERMINAL_AFTER_STATE_MISSING = "terminal_after_state_missing"
    MUTATION_EVENT_EVIDENCE_MISSING = "mutation_event_evidence_missing"
    MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN = (
        "mutation_event_receipt_parity_unproven"
    )
    EVENT_PROJECTION_RESIDUAL_PRESENT = "event_projection_residual_present"
    MIGRATION_EVENT_EVIDENCE_UNPROVEN = "migration_event_evidence_unproven"


class FiPromotionBatchRejectionCode(StrEnum):
    INPUT_SHAPE_INVALID = "input_shape_invalid"
    SUBJECT_IDENTITY_STALE = "subject_identity_stale"
    POPULATION_CONTRADICTION = "population_contradiction"
    RESOLVER_EVIDENCE_CONTRADICTION = "resolver_evidence_contradiction"
    TERMINAL_LANE_ORDER_INVALID = "terminal_lane_order_invalid"
    TERMINAL_DUPLICATE = "terminal_duplicate"
    TERMINAL_SUBJECT_SURPLUS = "terminal_subject_surplus"
    TERMINAL_SUBJECT_BINDING_MISMATCH = "terminal_subject_binding_mismatch"
    OCCUPANCY_ASSESSMENT_CONTRADICTION = "occupancy_assessment_contradiction"
    TERMINAL_IDENTITY_STALE = "terminal_identity_stale"
    BATCH_BEFORE_MISMATCH = "batch_before_mismatch"
    STATE_CHAIN_DISCONTINUITY = "state_chain_discontinuity"
    NO_APPLY_STATE_CHANGED = "no_apply_state_changed"
    LANDED_EVIDENCE_MISSING = "landed_evidence_missing"
    LANDED_EVIDENCE_CONTRADICTION = "landed_evidence_contradiction"
    MUTATION_EVENT_EVIDENCE_CONTRADICTION = (
        "mutation_event_evidence_contradiction"
    )
    MIGRATION_EVENT_EVIDENCE_CONTRADICTION = (
        "migration_event_evidence_contradiction"
    )
    MUTATION_BOUNDARY_PROOF_CONTRADICTION = (
        "mutation_boundary_proof_contradiction"
    )
    FINDING_ACCOUNT_CONTRADICTION = "finding_account_contradiction"
    IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION = (
        "idempotent_no_write_evidence_contradiction"
    )


class FiPromotionBatchExecutionStatus(StrEnum):
    ALL_MEMBERS_APPLIED = "all_members_applied"
    CLEAN_TERMINALS_ACCOUNTED = "clean_terminals_accounted"
    NON_APPLIED_TERMINAL_ACCOUNTED = "non_applied_terminal_accounted"
    PROJECTION_RESIDUAL_ACCOUNTED = "projection_residual_accounted"


class FiPromotionBatchAtomicStatus(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    ALL_MEMBERS_SEQUENTIALLY_ACCOUNTED = "all_members_sequentially_accounted"
    PARTIAL_LANDING_OBSERVED = "partial_landing_observed"


@dataclass(frozen=True, slots=True)
class FiPromotionApplyBatchClosed:
    execution_subject_root: str
    ordered_occurrences: tuple[FiPromotionApplyOccurrence, ...]
    batch_before: ImmutableIRStateSnapshot
    batch_after: ImmutableIRStateSnapshot
    write_receipts: tuple[WriteReceiptAccountRecord, ...]
    write_audits: tuple[ObservedWriteAuditAccountRecord, ...]
    landed_evidence: AccountLocalLandedEvidence
    mutation_boundary_evidence: AccountLocalMutationBoundaryEvidence
    mutation_boundary_proofs: tuple[MutationBoundaryProofAccountRecord, ...]
    idempotent_no_write_observations: tuple[
        FiIdempotentNoWriteObserved, ...
    ]
    findings: tuple[Finding, ...]
    occupancy_proofs: tuple[OccupancyProofRecord, ...]
    accepted_items: tuple[AcceptedAccountItem, ...]
    coverage: CoverageCertificate
    execution_status: FiPromotionBatchExecutionStatus
    atomic_status: FiPromotionBatchAtomicStatus

    disposition: ClassVar[FiPromotionBatchDisposition] = FiPromotionBatchDisposition.CLOSED
    phase: ClassVar[str] = "post_apply_batch_accounting"
    authorizes_mutation: ClassVar[bool] = False
    proves_occupancy_transition: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    @property
    def dependency_evidence(self) -> "FiPromotionDependencyEvidence":
        """Return the read-only CO5 evidence view for this closed batch.

        The adapter is intentionally lazy and remains outside the batch's
        stored/public fields.  It validates only typed closed-operation rows;
        missing FI predecessor/group bindings remain blocker rows and never
        alter the already-accounted sequential state chain.
        """

        from lawvm.finland.promotion_dependency import (
            build_fi_promotion_dependency_evidence,
        )

        # The local import avoids making the batch owner depend on its own
        # evidence adapter at module import time.
        return build_fi_promotion_dependency_evidence(
            execution_subject_root=self.execution_subject_root,
            occurrences=self.ordered_occurrences,
        )

    @property
    def operation_outcome_qualification(
        self,
    ) -> "FiOperationOutcomeQualificationReport":
        """Return the evidence-only terminal-outcome qualification for this batch."""

        from lawvm.finland.operation_outcome_qualification import (
            qualify_fi_operation_outcomes,
        )

        return qualify_fi_operation_outcomes(self)

    @property
    def operation_account_qualification(
        self,
    ) -> "FiOperationAccountQualificationReport":
        """Return the evidence-only actual-operation qualification for this batch."""

        from lawvm.finland.operation_account_qualification import (
            qualify_fi_operation_accounts,
        )

        return qualify_fi_operation_accounts(
            self,
            outcome_report=self.operation_outcome_qualification,
        )


def _occupancy_proof_for_occurrence(
    occurrence: FiPromotionApplyOccurrence,
) -> OccupancyProofRecord | None:
    assessment = occurrence.assessment
    if (
        type(assessment) is not FiPreApplyOccupancyAssessed
        or assessment.assessment_status
        is not FiPreApplyOccupancyAssessmentStatus.COMPATIBLE
    ):
        return None
    transition = assessment.predicted_transition
    contract = occurrence.operation_frame.execution_contract
    if transition is None or contract is None:
        return None
    slot_identity = occupancy_slot_identity_for_resolver_path(
        assessment.target_path
    )
    return OccupancyProofRecord(
        member_ordinal=occurrence.member_ordinal,
        subject_leaf_hash=occurrence.subject_leaf_hash,
        slot_identity=slot_identity,
        observed_before=SlotState(
            identity=slot_identity,
            occupancy=assessment.observed_before,
        ),
        intended_action=assessment.intended_action,
        contract=contract,
        validated_transition=transition,
        disposition=ProofCheckStatus.CLEAN,
        reason_code=assessment.reason.value,
    )


@dataclass(frozen=True, slots=True)
class FiPromotionApplyBatchIncomplete:
    execution_subject_root: str
    ordered_occurrences: tuple[FiPromotionApplyOccurrence, ...]
    terminal_residuals: tuple[FiPromotionApplyTerminalResidual, ...]
    missing_member_ordinals: tuple[int, ...]
    missing_sequence_ordinals: tuple[int, ...]
    reasons: tuple[FiPromotionBatchIncompleteReason, ...]
    coverage: CoverageCertificate

    disposition: ClassVar[FiPromotionBatchDisposition] = (
        FiPromotionBatchDisposition.INCOMPLETE
    )
    phase: ClassVar[str] = "post_apply_batch_accounting"
    authorizes_mutation: ClassVar[bool] = False
    proves_occupancy_transition: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class FiPromotionApplyBatchRejected:
    code: FiPromotionBatchRejectionCode
    diagnostic: str
    carrier_path: str = ""
    expected: str = ""
    actual: str = ""

    disposition: ClassVar[FiPromotionBatchDisposition] = FiPromotionBatchDisposition.REJECTED
    phase: ClassVar[str] = "post_apply_batch_accounting"
    authorizes_mutation: ClassVar[bool] = False
    proves_occupancy_transition: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPromotionBatchRejectionCode:
            raise TypeError("code must be exactly FiPromotionBatchRejectionCode")
        for field_name, value in (
            ("diagnostic", self.diagnostic),
            ("carrier_path", self.carrier_path),
            ("expected", self.expected),
            ("actual", self.actual),
        ):
            if (
                type(value) is not str
                or value != value.strip()
                or value != nfc(value)
                or len(value) > 400
            ):
                raise ValueError(f"{field_name} must be bounded canonical NFC text")
        if not self.diagnostic:
            raise ValueError("diagnostic must be non-empty")


FiPromotionApplyBatchResult: TypeAlias = (
    FiPromotionApplyBatchClosed
    | FiPromotionApplyBatchIncomplete
    | FiPromotionApplyBatchRejected
)


def _authorized_noops_for_closed_batch(
    closed_batch: FiPromotionApplyBatchClosed,
    resolver_evidence: AccountLocalResolverEvidence,
) -> tuple[AuthorizedNoOpDisposition, ...]:
    """Project only the exact FI absent-target repeal proof into core's lane."""

    resolver_by_member = {
        record.member_ordinal: record
        for record in resolver_evidence.resolver_bindings
    }
    proof_by_member = {
        record.member_ordinal: record
        for record in closed_batch.mutation_boundary_proofs
    }
    records: list[AuthorizedNoOpDisposition] = []
    for occurrence in closed_batch.ordered_occurrences:
        if (
            occurrence.terminal_status
            is not FiPromotionApplyTerminalStatus.NO_APPLY_PASS
        ):
            continue
        observation = occurrence.idempotent_no_write_observation
        assessment = occurrence.assessment
        if (
            type(observation) is not FiIdempotentNoWriteObserved
            or type(assessment) is not FiPreApplyOccupancyNotApplicable
            or assessment.prior_noop_proposition is None
        ):
            raise ValueError(
                "FI NO_APPLY_PASS lacks the exact reconstructed absent-target "
                "repeal proposition and observation"
            )
        resolver_record = resolver_by_member.get(occurrence.member_ordinal)
        boundary_record = proof_by_member.get(occurrence.member_ordinal)
        disposition = FI_TOTALIZATION_TABLE.lookup(
            observation.action,
            observation.failure_class,
        )
        if (
            resolver_record is None
            or boundary_record is None
            or type(disposition) is not NoopIdempotent
            or disposition.code != observation.noop_code
        ):
            raise ValueError(
                "FI authorized no-op lacks its exact resolver, totalization, "
                "or mutation-boundary proof join"
            )
        records.append(
            AuthorizedNoOpDisposition(
                member_ordinal=observation.member_ordinal,
                subject_leaf_hash=observation.subject_leaf_hash,
                noop=disposition,
                authorization_rule_id=(
                    assessment.prior_noop_proposition.rule_id
                ),
                resolver_binding_id=resolver_record.binding.binding_id,
                mutation_boundary_proof_id=boundary_record.proof.proof_id,
                occupancy_reason_code=assessment.reason.value,
            )
        )
    return tuple(records)


@dataclass(frozen=True, slots=True)
class FiTransitionAccountPreflightChecked:
    """Process-local FI adapter check around one core-checked transition."""

    core_checks: CoreTransitionAccountChecksPassed
    execution_subject: ExecutionSubjectDescriptor
    resolver_evidence: AccountLocalResolverEvidence
    authorized_noops: tuple[AuthorizedNoOpDisposition, ...] = ()
    noop_occurrences: tuple[FiPromotionApplyOccurrence, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    proves_runner_provenance: ClassVar[bool] = False
    proves_adapter_reconstruction: ClassVar[bool] = True
    proves_target_work_selection: ClassVar[bool] = False
    proves_temporal_selection: ClassVar[bool] = False
    emits_transition_account: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.core_checks) is not CoreTransitionAccountChecksPassed:
            raise TypeError(
                "core_checks must be exactly CoreTransitionAccountChecksPassed"
            )
        if type(self.execution_subject) is not ExecutionSubjectDescriptor:
            raise TypeError(
                "execution_subject must be exactly ExecutionSubjectDescriptor"
            )
        if type(self.resolver_evidence) is not AccountLocalResolverEvidence:
            raise TypeError(
                "resolver_evidence must be exactly AccountLocalResolverEvidence"
            )
        if type(self.authorized_noops) is not tuple or any(
            type(record) is not AuthorizedNoOpDisposition
            for record in self.authorized_noops
        ):
            raise TypeError(
                "authorized_noops must be an exact tuple of "
                "AuthorizedNoOpDisposition"
            )
        if type(self.noop_occurrences) is not tuple or any(
            type(record) is not FiPromotionApplyOccurrence
            for record in self.noop_occurrences
        ):
            raise TypeError(
                "noop_occurrences must be an exact tuple of FI apply occurrences"
            )
        if not (
            len(self.authorized_noops)
            == len(self.noop_occurrences)
            and self.core_checks.retained_authorized_noops()
            == self.authorized_noops
            and self.execution_subject.recompute_root()
            == self.core_checks.execution_subject_root
        ):
            raise ValueError(
                "FI adapter no-op proof lanes do not equal the retained core account"
            )
        member_by_ordinal = {
            member.member_ordinal: member
            for member in self.execution_subject.members
        }
        expected_member_ordinals = tuple(member_by_ordinal)
        resolver_records = self.resolver_evidence.resolver_bindings
        if (
            type(resolver_records) is not tuple
            or tuple(record.member_ordinal for record in resolver_records)
            != expected_member_ordinals
        ):
            raise ValueError(
                "FI adapter resolver evidence does not equal the ordered "
                "execution-subject denominator"
            )
        resolver_record_by_ordinal = {
            record.member_ordinal: record
            for record in resolver_records
        }
        resolver_by_ordinal = {
            ordinal: capture_resolver_binding_account_record(record)
            for ordinal, record in resolver_record_by_ordinal.items()
        }
        if (
            tuple(resolver_by_ordinal.values())
            != self.core_checks.retained_resolver_bindings()
        ):
            raise ValueError(
                "FI adapter resolver evidence differs from the retained core lane"
            )
        for index, (authorized, occurrence) in enumerate(
            zip(
                self.authorized_noops,
                self.noop_occurrences,
                strict=True,
            )
        ):
            assessment = occurrence.assessment
            observation = occurrence.idempotent_no_write_observation
            if (
                type(assessment) is not FiPreApplyOccupancyNotApplicable
                or type(assessment.prior_noop_proposition)
                is not FiRepealTargetAbsentIdempotentProposition
                or type(observation) is not FiIdempotentNoWriteObserved
            ):
                raise ValueError(
                    "FI adapter no-op occurrence lacks its exact typed proof pair"
                )
            proposition = assessment.prior_noop_proposition
            frame = occurrence.operation_frame
            member = member_by_ordinal.get(authorized.member_ordinal)
            resolver_record = resolver_record_by_ordinal.get(
                authorized.member_ordinal
            )
            resolver = resolver_by_ordinal.get(authorized.member_ordinal)
            target_path = tuple(frame.legal_operation.target.path)
            if (
                member is None
                or resolver_record is None
                or resolver is None
                or type(occurrence.after_state)
                is not ImmutableIRStateSnapshot
                or type(occurrence.state_identity_changed) is not bool
            ):
                raise ValueError(
                    "FI adapter no-op occurrence lacks its exact subject, "
                    "resolver, or terminal state frame"
                )
            rebuilt_proposition = (
                build_fi_repeal_target_absent_idempotent_proposition(
                    state=ReplayState(
                        ir=occurrence.before_state.to_ir_node()
                    ),
                    rop=occurrence.resolved_op,
                    member=member,
                    resolver_record=resolver_record,
                    execution_subject_root=(
                        self.core_checks.execution_subject_root
                    ),
                    apply_sequence_ordinal=(
                        occurrence.apply_sequence_ordinal
                    ),
                )
            )
            for event in occurrence.mutation_events:
                event_issue = _validate_mutation_event(
                    event,
                    expected_operation_id=member.operation_id(),
                )
                if event_issue:
                    raise ValueError(
                        "FI adapter no-op mutation event violates the "
                        f"production grammar: {event_issue}"
                    )
            rebuilt_observation = observe_fi_idempotent_no_write(
                member_ordinal=occurrence.member_ordinal,
                subject_leaf_hash=occurrence.subject_leaf_hash,
                resolver_binding_account_leaf_hash=(
                    occurrence.resolver_binding_account_leaf_hash
                ),
                assessment=occurrence.assessment,
                resolved_op=occurrence.resolved_op,
                operation_frame=occurrence.operation_frame,
                terminal_status=occurrence.terminal_status,
                before_state=occurrence.before_state,
                after_state=occurrence.after_state,
                state_identity_changed=occurrence.state_identity_changed,
                landed_write_evidence=occurrence.landed_write_evidence,
                failed_records=occurrence.failed_records,
                mutation_events=occurrence.mutation_events,
                migration_events=occurrence.migration_events,
            )
            if (
                rebuilt_proposition != proposition
                or rebuilt_observation != observation
                or authorized.member_ordinal != proposition.member_ordinal
                or authorized.member_ordinal != observation.member_ordinal
                or authorized.member_ordinal != occurrence.member_ordinal
                or authorized.subject_leaf_hash != proposition.subject_leaf_hash
                or authorized.subject_leaf_hash != observation.subject_leaf_hash
                or authorized.subject_leaf_hash != member.member_leaf_hash
                or authorized.noop.code != proposition.noop_code
                or authorized.noop.code != observation.noop_code
                or authorized.authorization_rule_id != proposition.rule_id
                or authorized.resolver_binding_id != resolver.binding.binding_id
                or authorized.occupancy_reason_code
                != FiPreApplyOccupancyNotApplicableReason
                .TARGET_OUTSIDE_SECTION_SLOT_MODEL.value
                or assessment.reason
                is not FiPreApplyOccupancyNotApplicableReason
                .TARGET_OUTSIDE_SECTION_SLOT_MODEL
                or observation.prior_noop_proposition_root
                != proposition.proposition_root
                or proposition.recompute_root() != proposition.proposition_root
                or proposition.execution_subject_root
                != self.core_checks.execution_subject_root
                or proposition.subject_operation_commitment
                != observation.subject_operation_commitment
                or proposition.subject_operation_commitment
                != frame.closed_executable_operation_hash
                or frame.closed_executable_operation_hash
                != canonical_json_hash(member._parsed_operation())
                or proposition.legal_operation_projection_hash
                != observation.legal_operation_projection_hash
                or proposition.legal_operation_projection_hash
                != frame.legal_operation_projection_hash
                or proposition.resolver_binding_account_leaf_hash
                != observation.resolver_binding_account_leaf_hash
                or proposition.resolver_binding_account_leaf_hash
                != resolver.resolver_binding_account_leaf_hash
                or proposition.normalized_target_path
                != observation.target_path
                or proposition.normalized_target_path != target_path
                or proposition.normalized_parent_path
                != observation.parent_path
                or proposition.normalized_parent_path != target_path[:-1]
                or proposition.before_state_root
                != self.core_checks.before_state_root
                or proposition.before_state_root != observation.before_state_root
                or proposition.expected_after_state_root
                != observation.after_state_root
                or observation.after_state_root
                != self.core_checks.after_state_root
            ):
                raise ValueError(
                    "FI adapter no-op classification proof lanes disagree at "
                    f"member {index}"
                )


class FiAuthorizedNoOpQualificationStatus(StrEnum):
    VERIFIED = "VERIFIED"


@dataclass(frozen=True, slots=True)
class FiAuthorizedNoOpTransitionAccountQualificationRC0:
    """FI-owned qualification for the exact absent-target repeal profile.

    Core checks only the neutral account structure.  This process-local carrier
    retains the FI proposition and post-apply observation that justify the
    semantic no-op classification; it is not replay or publication authority.
    """

    preflight: FiTransitionAccountPreflightChecked

    qualification_status: ClassVar[FiAuthorizedNoOpQualificationStatus] = (
        FiAuthorizedNoOpQualificationStatus.VERIFIED
    )
    validation_profile_id: ClassVar[str] = (
        FI_TRANSITION_ACCOUNT_SINGLETON_AUTHORIZED_NOOP_PROFILE_RC0
    )
    authorizes_mutation: ClassVar[bool] = False
    proves_independent_reconstruction: ClassVar[bool] = False
    proves_adapter_reconstruction: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if type(self.preflight) is not FiTransitionAccountPreflightChecked:
            raise TypeError(
                "preflight must be exactly FiTransitionAccountPreflightChecked"
            )
        if (
            len(self.preflight.authorized_noops) != 1
            or len(self.preflight.noop_occurrences) != 1
            or self.preflight.core_checks.before_state_root
            != self.preflight.core_checks.after_state_root
        ):
            raise ValueError(
                "FI authorized-noop qualification requires the exact singleton "
                "zero-write transition-account profile"
            )

    @property
    def account(self) -> _TransitionAccountRC0:
        return self.preflight.core_checks.provisional_account_value()


FiPromotionTransitionPreflightResult: TypeAlias = (
    TransitionAccountPreflightResult | FiTransitionAccountPreflightChecked
)
FiPromotionTransitionQualificationResult: TypeAlias = (
    TransitionAccountPreflightResult
    | TransitionAccountValidationResultRC0
    | FiAuthorizedNoOpTransitionAccountQualificationRC0
)


def _transition_preflight_rejected(
    code: TransitionAccountPreflightRejectionCode,
    message: str,
    *,
    path: str = "",
    expected: str = "",
    actual: str = "",
) -> TransitionAccountPreflightResult:
    """Construct one bounded rejection without importing core-private helpers."""

    return TransitionAccountPreflightResult(
        rejection=TransitionAccountPreflightRejection(
            code=code,
            message=nfc(message.strip())[:400],
            carrier_path=nfc(path.strip())[:400],
            expected_commitment=nfc(expected.strip())[:400],
            actual_commitment=nfc(actual.strip())[:400],
        )
    )


def _rejected(
    code: FiPromotionBatchRejectionCode,
    diagnostic: str,
    *,
    path: str = "",
    expected: str = "",
    actual: str = "",
) -> FiPromotionApplyBatchRejected:
    return FiPromotionApplyBatchRejected(
        code=code,
        diagnostic=nfc(diagnostic.strip())[:400],
        carrier_path=nfc(path.strip())[:400],
        expected=nfc(expected.strip())[:400],
        actual=nfc(actual.strip())[:400],
    )


def _validate_population(
    subject: ExecutionSubjectDescriptor,
    population: AccountLocalSubjectPopulation,
) -> FiPromotionApplyBatchRejected | None:
    if type(population) is not AccountLocalSubjectPopulation:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "subject population has the wrong exact carrier type",
            path="occurrence_population",
        )
    dispositions = population.dispositions
    if type(dispositions) is not FilterResult:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "subject population dispositions have the wrong exact carrier type",
            path="occurrence_population.dispositions",
        )
    if type(dispositions.accepted_items) is not tuple:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "accepted population lane must be an exact tuple",
            path="occurrence_population.dispositions.accepted_items",
        )
    if dispositions.rejected_items or dispositions.pending_items:
        return _rejected(
            FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
            "executable batch population contains rejected or pending members",
            path="occurrence_population.dispositions",
        )
    records = dispositions.accepted_items
    if len(records) != len(subject.members):
        return _rejected(
            FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
            "accepted population does not equal the execution-subject denominator",
            path="occurrence_population.dispositions.accepted_items",
            expected=str(len(subject.members)),
            actual=str(len(records)),
        )
    expected_coverage = CoverageCertificate(
        unit="account_local_execution_subject_members",
        total=len(subject.members),
        owned=len(subject.members),
        benign=0,
        residual=0,
        violation=0,
        totality_claimed=True,
    )
    if population.coverage != expected_coverage or population.pending_residual_mirrors:
        return _rejected(
            FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
            "subject population coverage or pending mirror lane is inconsistent",
            path="occurrence_population",
        )
    for index, (record, member) in enumerate(zip(records, subject.members, strict=True)):
        if type(record) is not ClosedOperationSubjectRecord:
            return _rejected(
                FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                "accepted population record has the wrong exact type",
                path=f"occurrence_population.accepted_items[{index}]",
            )
        try:
            live_record_leaf = record.recompute_leaf_hash()
        except (TypeError, ValueError) as error:
            return _rejected(
                FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
                str(error) or type(error).__name__,
                path=f"occurrence_population.accepted_items[{index}]",
            )
        if live_record_leaf != record.closed_operation_subject_leaf_hash:
            return _rejected(
                FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
                "accepted population record cached identity is stale",
                path=f"occurrence_population.accepted_items[{index}]",
            )
        expected_fields = (
            record.member_ordinal == member.member_ordinal,
            record.member_leaf_hash == member.member_leaf_hash,
            record.candidate_claim_id == member.candidate_claim.candidate_claim_id,
            record.candidate_id == member.candidate_claim.candidate_id(),
            record.op_id_trace == member.operation_id(),
            record.resolver_binding_id == member.resolver_binding_id,
        )
        if not all(expected_fields):
            return _rejected(
                FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
                "accepted population record disagrees with its subject member",
                path=f"occurrence_population.accepted_items[{index}]",
            )
    return None


def _capture_resolver_records(
    subject: ExecutionSubjectDescriptor,
    resolver_evidence: AccountLocalResolverEvidence,
) -> tuple[
    tuple[ResolverBindingAccountRecord, ...] | None,
    FiPromotionApplyBatchRejected | None,
]:
    if type(resolver_evidence) is not AccountLocalResolverEvidence:
        return None, _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "resolver evidence has the wrong exact carrier type",
            path="resolver_evidence",
        )
    records = resolver_evidence.resolver_bindings
    if type(records) is not tuple or len(records) != len(subject.members):
        return None, _rejected(
            FiPromotionBatchRejectionCode.RESOLVER_EVIDENCE_CONTRADICTION,
            "resolver evidence does not equal the subject denominator",
            path="resolver_evidence.resolver_bindings",
        )
    captured_records: list[ResolverBindingAccountRecord] = []
    for index, (record, member) in enumerate(zip(records, subject.members, strict=True)):
        try:
            captured = capture_resolver_binding_account_record(record)
        except (TypeError, ValueError) as error:
            return None, _rejected(
                FiPromotionBatchRejectionCode.RESOLVER_EVIDENCE_CONTRADICTION,
                str(error) or type(error).__name__,
                path=f"resolver_evidence.resolver_bindings[{index}]",
            )
        if (
            captured.member_ordinal != member.member_ordinal
            or captured.subject_leaf_hash != member.member_leaf_hash
            or captured.binding.binding_id != member.resolver_binding_id
        ):
            return None, _rejected(
                FiPromotionBatchRejectionCode.RESOLVER_EVIDENCE_CONTRADICTION,
                "resolver evidence disagrees with its subject member",
                path=f"resolver_evidence.resolver_bindings[{index}]",
            )
        captured_records.append(captured)
    return tuple(captured_records), None


def _terminal_header(
    terminal: FiPromotionApplyOccurrence | FiPromotionApplyTerminalResidual,
) -> tuple[int, int, str, str, str]:
    return (
        terminal.member_ordinal,
        terminal.apply_sequence_ordinal,
        terminal.execution_subject_root,
        terminal.subject_leaf_hash,
        terminal.assessment.resolver_binding_account_leaf_hash,
    )


def _occupancy_assessment_contradiction(
    occurrence: FiPromotionApplyOccurrence,
    assessment: FiPreApplyOccupancyAssessed,
    resolver_record: ResolverBindingAccountRecord,
    action_family: FiClaimActionFamily,
) -> str:
    """Re-evaluate one assessed prediction from its typed before-state inputs."""

    binding = resolver_record.binding
    if (
        binding.binding_status != "resolved"
        or binding.target_path is None
        or binding.target_path != assessment.target_path
    ):
        return "assessed occupancy target disagrees with the captured resolver binding"
    try:
        legal_target = occurrence.resolved_op.resolved_target_address
        if legal_target is None:
            return "assessed occupancy claim has no resolved legal target"
        reconstructed_equivalence = FiResolverLegalPathEquivalenceWitness(
            resolver_target_path=binding.target_path,
            legal_target_path=tuple(legal_target.path),
        )
        if reconstructed_equivalence != assessment.target_equivalence:
            return "assessed resolver/legal target witness is not independently reproducible"
        before_state = ReplayState(ir=occurrence.before_state.to_ir_node())
        if action_family is not assessment.action_family:
            return "assessed occupancy action family disagrees with the typed operation"
        live_intent = occurrence.resolved_op.intent
        captured_contract = occurrence.operation_frame.execution_contract
        if (
            live_intent is None
            or captured_contract is None
            or live_intent.contract != captured_contract
            or _execution_contract_hash(live_intent.contract)
            != occurrence.operation_frame.execution_contract_hash
        ):
            return "live typed intent contract differs from its pre-apply capture"
        intent = dc_replace(live_intent, contract=captured_contract)
        evaluation = evaluate_fi_occupancy_policy(
            before_state,
            occurrence.resolved_op,
            intent,
            assessment.target_path,
            replay_history_ops=None,
            require_exception_closure=True,
        )
        if (
            evaluation.disposition
            is not FiOccupancyPolicyEvaluationDisposition.CHECKABLE
        ):
            return "assessed occupancy claim is not checkable under the FI policy owner"
        if evaluation.observed is not assessment.observed_before:
            return "assessed occupancy state disagrees with the captured before-state"
    except (ActionReconciliationError, AttributeError, TypeError, ValueError) as error:
        return str(error).strip() or type(error).__name__

    try:
        resulting = validate_transition(
            assessment.intended_action,
            assessment.observed_before,
        )
    except InvalidOccupancyTransition:
        if (
            assessment.assessment_status
            is FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
        ):
            return ""
        return "assessed clean occupancy transition is invalid under the typed table"

    if (
        assessment.assessment_status
        is FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
    ):
        return "assessed incompatible occupancy transition is valid under the typed table"
    if intent is None:
        return "assessed occupancy claim has no typed intent contract"
    if (
        assessment.observed_before not in intent.contract.occupancy.allowed_from
        or resulting is not intent.contract.occupancy.result
    ):
        return "assessed occupancy claim disagrees with the typed intent contract"
    transition = assessment.predicted_transition
    if (
        transition is None
        or transition.from_state is not assessment.observed_before
        or transition.action is not assessment.intended_action
        or transition.to_state is not resulting
    ):
        return "assessed occupancy prediction disagrees with independent reconstruction"
    return ""


def _validate_mutation_event(
    event: MutationEvent,
    *,
    expected_operation_id: str,
) -> str:
    if type(event) is not MutationEvent:
        return "mutation event has the wrong exact carrier type"
    for field_name, value in (
        ("op_id", event.op_id),
        ("source_statute", event.source_statute),
        ("action", event.action),
        ("helper", event.helper),
        ("outcome", event.outcome),
        ("intrinsic_operation_id", event.intrinsic_operation_id),
        ("failure_reason", event.failure_reason),
        ("reason_code", event.reason_code),
    ):
        if type(value) is not str or value != value.strip() or value != nfc(value):
            return f"MutationEvent.{field_name} is not canonical NFC text"
    if event.op_id != expected_operation_id:
        return "mutation event op_id disagrees with its execution-subject member"

    def _exact_path(value: object) -> bool:
        return type(value) is tuple and all(
            type(step) is tuple
            and len(step) == 2
            and type(step[0]) is str
            and type(step[1]) is str
            and bool(step[0].strip())
            and step[0] == step[0].strip()
            and step[1] == step[1].strip()
            and step[0] == nfc(step[0])
            and step[1] == nfc(step[1])
            for step in value
        )

    path_lanes = (
        event.consumed_paths,
        event.created_paths,
        event.removed_paths,
        event.replaced_paths,
        event.placeholder_created_paths,
        event.placeholder_consumed_paths,
    )
    if any(
        type(lane) is not tuple or any(not _exact_path(path) for path in lane)
        for lane in path_lanes
    ):
        return "mutation event path lane is not an exact tuple of typed tree paths"
    if (
        type(event.renumbered_paths) is not tuple
        or any(
            type(pair) is not tuple
            or len(pair) != 2
            or not _exact_path(pair[0])
            or not _exact_path(pair[1])
            for pair in event.renumbered_paths
        )
        or (
            event.resolved_target_path is not None
            and not _exact_path(event.resolved_target_path)
        )
        or (event.parent_path is not None and not _exact_path(event.parent_path))
    ):
        return "mutation event target, parent, or renumber path has invalid shape"
    if (
        type(event.declared_allowances) is not tuple
        or any(
            type(allowance) is not DeclaredMutationAllowance
            or type(allowance.kind) is not str
            or type(allowance.rule_id) is not str
            or type(allowance.note) is not str
            or any(
                value != value.strip() or value != nfc(value)
                for value in (
                    allowance.kind,
                    allowance.rule_id,
                    allowance.note,
                )
            )
            or type(allowance.paths) is not tuple
            or any(not _exact_path(path) for path in allowance.paths)
            for allowance in event.declared_allowances
        )
        or type(event.used_fallback_tags) is not tuple
        or any(
            type(tag) is not str or tag != tag.strip() or tag != nfc(tag)
            for tag in event.used_fallback_tags
        )
    ):
        return "mutation event allowance or fallback lane has invalid shape"
    if (
        event.operation_parse_witness is not None
        and type(event.operation_parse_witness) is not ParseWitness
    ):
        return "mutation event parse witness has the wrong exact carrier type"
    try:
        issues = (
            *validate_mutation_event_paths(event),
            *validate_mutation_event_allowances(event),
        )
        touched_paths = mutation_event_touched_paths(event)
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return str(error).strip() or type(error).__name__
    if issues:
        return "; ".join(issues)
    outcome_family = mutation_event_outcome_family(event.outcome)
    if outcome_family == "unknown":
        return "mutation event outcome is outside the registered accounting families"
    if outcome_family in {"applied", "failed_after_write"} and not touched_paths:
        return "landed mutation event carries no touched paths"
    if outcome_family in {"failed", "skipped"} and touched_paths:
        return "failed or skipped mutation event carries touched paths"
    return ""


def _validate_migration_event_record(
    event: FiMigrationEventRecord,
    *,
    expected_source_statute: str | None,
) -> str:
    if type(event) is not FiMigrationEventRecord:
        return "migration event has the wrong exact carrier type"
    witness = event.witness
    if type(witness) is not FiMigrationWitnessRecord:
        return "migration witness has the wrong exact carrier type"
    try:
        _validate_legal_address(event.from_address, "migration from_address")
        _validate_legal_address(event.to_address, "migration to_address")
        rebuilt_witness = FiMigrationWitnessRecord(
            disposition=witness.disposition,
            string_map_entries=witness.string_map_entries,
            residual_type=witness.residual_type,
        )
        rebuilt = FiMigrationEventRecord(
            event_id=event.event_id,
            kind=event.kind,
            from_address=event.from_address,
            to_address=event.to_address,
            effective=event.effective,
            source_statute=event.source_statute,
            witness=rebuilt_witness,
        )
    except (AttributeError, TypeError, ValueError) as error:
        return str(error).strip() or type(error).__name__
    if rebuilt != event:
        return "migration event does not round-trip through its exact carrier"
    entries = witness.string_map_entries
    if len({key for key, _ in entries}) != len(entries):
        return "migration witness string map contains duplicate keys"
    if len(witness.residual_type) > 400:
        return "migration witness residual type exceeds the accounting bound"
    if (
        expected_source_statute is not None
        and event.source_statute != expected_source_statute
    ):
        return "migration source_statute disagrees with its apply occurrence"
    if event.from_address == event.to_address:
        return "migration event does not change legal address"
    return ""


def _mutation_events_cover_receipt(
    events: tuple[MutationEvent, ...],
    receipt: WriteReceipt,
) -> bool:
    """Check symmetric normalized prefix coverage without granting authority."""

    event_paths = tuple(
        dict.fromkeys(
            _normalize_receipt_path_for_comparison(path)
            for event in events
            for path in mutation_event_touched_paths(event)
        )
    )
    receipt_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.declared_footprint()
    )

    return bool(event_paths) and bool(receipt_paths) and all(
        _path_covered(path, receipt_paths) for path in event_paths
    ) and all(_path_covered(path, event_paths) for path in receipt_paths)


def _path_covered(
    path: tuple[tuple[str, str], ...],
    candidates: tuple[tuple[tuple[str, str], ...], ...],
) -> bool:
    return any(
        path == candidate
        or (
            bool(path)
            and bool(candidate)
            and _paths_consistent_under_prefix(path, candidate)
        )
        for candidate in candidates
    )


def _migration_events_cover_receipt(
    events: tuple[FiMigrationEventRecord, ...],
    receipt: WriteReceipt,
) -> bool:
    receipt_paths = tuple(
        _normalize_receipt_path_for_comparison(path)
        for path in receipt.declared_footprint()
    )
    if not receipt_paths:
        return False
    for event in events:
        for address in (event.from_address, event.to_address):
            if address.special is not None or address.ordinals or address.root is not None:
                return False
            path = _normalize_receipt_path_for_comparison(address.path)
            if not _path_covered(path, receipt_paths):
                return False
    return True


def finalize_fi_promotion_apply_batch(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    occurrence_population: AccountLocalSubjectPopulation,
    resolver_evidence: AccountLocalResolverEvidence,
    expected_batch_before: ImmutableIRStateSnapshot,
    occurrences: tuple[FiPromotionApplyOccurrence, ...],
    terminal_residuals: tuple[FiPromotionApplyTerminalResidual, ...],
) -> FiPromotionApplyBatchResult:
    """Close one FI promotion apply batch without minting execution authority."""

    if type(execution_subject) is not ExecutionSubjectDescriptor:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject has the wrong exact carrier type",
            path="execution_subject",
        )
    if len(execution_subject.members) > _MAX_BATCH_MEMBERS:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject exceeds the FI promotion batch resource bound",
            path="execution_subject.members",
        )
    try:
        live_subject_root = execution_subject.recompute_root()
        member_identities_stale = any(
            member.recompute_leaf_hash() != member.member_leaf_hash
            for member in execution_subject.members
        )
    except (TypeError, ValueError) as error:
        return _rejected(
            FiPromotionBatchRejectionCode.SUBJECT_IDENTITY_STALE,
            str(error) or type(error).__name__,
            path="execution_subject",
        )
    if (
        live_subject_root != execution_subject.execution_subject_root
        or member_identities_stale
    ):
        return _rejected(
            FiPromotionBatchRejectionCode.SUBJECT_IDENTITY_STALE,
            "execution subject or member cached identity is stale",
            path="execution_subject",
        )
    population_rejection = _validate_population(execution_subject, occurrence_population)
    if population_rejection is not None:
        return population_rejection
    try:
        accepted_items = tuple(
            AcceptedAccountItem(
                member_ordinal=record.member_ordinal,
                subject_leaf_hash=record.member_leaf_hash,
            )
            for record in occurrence_population.dispositions.accepted_items
        )
    except (TypeError, ValueError) as error:
        return _rejected(
            FiPromotionBatchRejectionCode.POPULATION_CONTRADICTION,
            str(error).strip() or type(error).__name__,
            path="occurrence_population.dispositions.accepted_items",
        )
    resolver_records, resolver_rejection = _capture_resolver_records(
        execution_subject, resolver_evidence
    )
    if resolver_rejection is not None:
        return resolver_rejection
    if resolver_records is None:
        raise AssertionError("invariant violated: resolver_records is not None")
    resolver_by_member_ordinal = {
        record.member_ordinal: record for record in resolver_records
    }
    if type(expected_batch_before) is not ImmutableIRStateSnapshot:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "expected batch-before has the wrong exact snapshot type",
            path="expected_batch_before",
        )
    try:
        expected_before_root = expected_batch_before.recompute_root()
    except (TypeError, ValueError) as error:
        return _rejected(
            FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
            str(error) or type(error).__name__,
            path="expected_batch_before",
        )
    if expected_before_root != expected_batch_before.snapshot_root:
        return _rejected(
            FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
            "expected batch-before cached root is stale",
            path="expected_batch_before.snapshot_root",
        )
    if type(occurrences) is not tuple or type(terminal_residuals) is not tuple:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "terminal lanes must be exact tuples",
            path="terminals",
        )
    if len(occurrences) + len(terminal_residuals) > _MAX_BATCH_MEMBERS:
        return _rejected(
            FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
            "terminal lanes exceed the FI promotion batch resource bound",
            path="terminals",
        )
    for lane_name, lane in (
        ("occurrences", occurrences),
        ("terminal_residuals", terminal_residuals),
    ):
        expected_type = (
            FiPromotionApplyOccurrence
            if lane_name == "occurrences"
            else FiPromotionApplyTerminalResidual
        )
        if any(type(item) is not expected_type for item in lane):
            return _rejected(
                FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                "terminal lane value has the wrong exact carrier type",
                path=lane_name,
            )
        ordinals = tuple(item.apply_sequence_ordinal for item in lane)
        if any(type(ordinal) is not int or ordinal < 0 for ordinal in ordinals):
            return _rejected(
                FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                "terminal invocation ordinal must be an exact non-negative int",
                path=lane_name,
            )
        if ordinals != tuple(sorted(ordinals)) or len(ordinals) != len(set(ordinals)):
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_LANE_ORDER_INVALID,
                "terminal lane is not strictly ordered by unique invocation ordinal",
                path=lane_name,
            )
    terminal_by_sequence: dict[
        int, FiPromotionApplyOccurrence | FiPromotionApplyTerminalResidual
    ] = {}
    for lane_name, lane, expected_type in (
        ("occurrences", occurrences, FiPromotionApplyOccurrence),
        ("terminal_residuals", terminal_residuals, FiPromotionApplyTerminalResidual),
    ):
        for index, terminal in enumerate(lane):
            if type(terminal) is not expected_type:
                return _rejected(
                    FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                    "terminal lane value has the wrong exact carrier type",
                    path=f"{lane_name}[{index}]",
                )
            try:
                owned_assessment = dc_replace(terminal.assessment)
                if type(terminal) is FiPromotionApplyOccurrence:
                    owned_apply_audit = (
                        dc_replace(terminal.apply_audit)
                        if terminal.apply_audit is not None
                        else None
                    )
                    evidence = terminal.landed_write_evidence
                    owned_evidence = None
                    if evidence is not None:
                        owned_evidence = dc_replace(
                            evidence,
                            receipt=dc_replace(evidence.receipt),
                            audit=dc_replace(evidence.audit),
                        )
                    terminal = dc_replace(
                        terminal,
                        assessment=owned_assessment,
                        apply_audit=owned_apply_audit,
                        landed_write_evidence=owned_evidence,
                    )
                else:
                    terminal = dc_replace(terminal, assessment=owned_assessment)
            except (AttributeError, TypeError, ValueError) as error:
                return _rejected(
                    FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
                    str(error) or type(error).__name__,
                    path=f"{lane_name}[{index}]",
                )
            ordinal = terminal.apply_sequence_ordinal
            if ordinal in terminal_by_sequence:
                return _rejected(
                    FiPromotionBatchRejectionCode.TERMINAL_DUPLICATE,
                    "one invocation ordinal occurs in multiple terminal lanes",
                    path="terminals",
                    actual=str(ordinal),
                )
            terminal_by_sequence[ordinal] = terminal
    members = execution_subject.members
    member_by_ordinal = {member.member_ordinal: member for member in members}
    terminal_member_ordinals: set[int] = set()
    for sequence_ordinal, terminal in terminal_by_sequence.items():
        if sequence_ordinal >= len(members):
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_SURPLUS,
                "terminal invocation is outside the execution subject denominator",
                path=f"terminals[{sequence_ordinal}]",
            )
        if type(terminal.assessment) not in {
            FiPreApplyOccupancyAssessed,
            FiPreApplyOccupancyNotApplicable,
            FiPreApplyOccupancyUnresolved,
        }:
            return _rejected(
                FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                "terminal assessment has the wrong exact sum arm",
                path=f"terminals[{sequence_ordinal}].assessment",
            )
        if type(terminal.before_state) is not ImmutableIRStateSnapshot:
            return _rejected(
                FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                "terminal before-state has the wrong exact snapshot type",
                path=f"terminals[{sequence_ordinal}].before_state",
            )
        member_ordinal, actual_sequence, subject_root, member_leaf, resolver_leaf = (
            _terminal_header(terminal)
        )
        member = member_by_ordinal.get(member_ordinal)
        if member is None:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_SURPLUS,
                "terminal member ordinal is outside the execution subject",
                path=f"terminals[{sequence_ordinal}].member_ordinal",
            )
        if member_ordinal in terminal_member_ordinals:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_DUPLICATE,
                "one execution-subject member has multiple terminal records",
                path=f"terminals[{sequence_ordinal}].member_ordinal",
            )
        terminal_member_ordinals.add(member_ordinal)
        assessment = terminal.assessment
        if (
            actual_sequence != sequence_ordinal
            or member_leaf != member.member_leaf_hash
            or subject_root != live_subject_root
            or resolver_leaf
            != resolver_by_member_ordinal[
                member_ordinal
            ].resolver_binding_account_leaf_hash
            or assessment.member_ordinal != terminal.member_ordinal
            or assessment.apply_sequence_ordinal != terminal.apply_sequence_ordinal
            or assessment.execution_subject_root != terminal.execution_subject_root
            or assessment.subject_leaf_hash != terminal.subject_leaf_hash
        ):
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH,
                "terminal header does not bind the scheduled subject member",
                path=f"terminals[{sequence_ordinal}]",
            )
        if type(terminal) is FiPromotionApplyOccurrence:
            occurrence = terminal
            try:
                action_family = reconcile_action_family(
                    occurrence.resolved_op,
                    presented_projection=member.closed_executable_operation,
                    presented_action_family=member.candidate_claim.action_family(),
                )
                frame = occurrence.operation_frame
                if type(frame) is not FiAppliedOperationValidationFrame:
                    raise TypeError(
                        "operation_frame must be exactly "
                        "FiAppliedOperationValidationFrame"
                    )
                live_legal_operation = occurrence.resolved_op.op.lo
                if type(live_legal_operation) is not LegalOperation:
                    raise TypeError(
                        "resolved operation has no exact LegalOperation owner"
                    )
                if (
                    frame.member_ordinal != member.member_ordinal
                    or frame.subject_leaf_hash != member.member_leaf_hash
                    or canonical_json_hash(member.closed_executable_operation)
                    != frame.closed_executable_operation_hash
                    or canonical_json_hash(
                        extract_closed_executable_operation(occurrence.resolved_op)
                    )
                    != frame.closed_executable_operation_hash
                    or fi_composite_operation_projection(
                        frame.legal_operation
                    ).selected_hash
                    != frame.legal_operation_projection_hash
                    or fi_composite_operation_projection_for_resolved_op(
                        occurrence.resolved_op
                    ).selected_hash
                    != frame.legal_operation_projection_hash
                    or _execution_contract_hash(frame.execution_contract)
                    != frame.execution_contract_hash
                ):
                    raise ValueError(
                        "operation validation frame is stale or differs from "
                        "the scheduled member"
                    )
            except (ActionReconciliationError, TypeError, ValueError) as error:
                return _rejected(
                    FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH,
                    str(error) or type(error).__name__,
                    path=f"terminals[{sequence_ordinal}].resolved_op",
                )
            if type(assessment) is FiPreApplyOccupancyAssessed:
                contradiction = _occupancy_assessment_contradiction(
                    occurrence,
                    assessment,
                    resolver_by_member_ordinal[member_ordinal],
                    action_family,
                )
                if contradiction:
                    return _rejected(
                        FiPromotionBatchRejectionCode
                        .OCCUPANCY_ASSESSMENT_CONTRADICTION,
                        contradiction,
                        path=f"terminals[{sequence_ordinal}].assessment",
                    )
            if (
                occurrence.resolver_binding_account_leaf_hash
                != assessment.resolver_binding_account_leaf_hash
            ):
                return _rejected(
                    FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH,
                    "occurrence resolver header disagrees with its assessment",
                    path=f"terminals[{sequence_ordinal}].resolver_binding_account_leaf_hash",
                )
            if occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION:
                if occurrence.apply_audit is not None:
                    return _rejected(
                        FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH,
                        "exception occurrence carries a normal terminal audit",
                        path=f"terminals[{sequence_ordinal}].apply_audit",
                    )
            elif (
                occurrence.apply_audit is None
                or occurrence.apply_audit.disposition is not occurrence.terminal_status
                or occurrence.apply_audit.op_id != member.operation_id()
            ):
                return _rejected(
                    FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH,
                    "normal occurrence audit disagrees with its terminal/member",
                    path=f"terminals[{sequence_ordinal}].apply_audit",
                )
        try:
            before_root = terminal.before_state.recompute_root()
        except (TypeError, ValueError) as error:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
                str(error) or type(error).__name__,
                path=f"terminals[{sequence_ordinal}].before_state",
            )
        if before_root != terminal.before_state.snapshot_root:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
                "terminal before-state cached root is stale",
                path=f"terminals[{sequence_ordinal}].before_state",
            )

    missing_sequence = tuple(
        ordinal for ordinal in range(len(members)) if ordinal not in terminal_by_sequence
    )
    missing_member_ordinals = tuple(
        member.member_ordinal
        for member in members
        if member.member_ordinal not in terminal_member_ordinals
    )
    ordered_occurrences: list[FiPromotionApplyOccurrence] = []
    ordered_residuals: list[FiPromotionApplyTerminalResidual] = []
    receipt_records: list[WriteReceiptAccountRecord] = []
    audit_records: list[ObservedWriteAuditAccountRecord] = []
    landed_frames: list[LandedWriteValidationFrame] = []
    mutation_boundary_frames: list[MutationBoundaryValidationFrame] = []
    idempotent_no_write_observations: list[
        FiIdempotentNoWriteObserved
    ] = []
    incomplete_reasons: set[FiPromotionBatchIncompleteReason] = set()
    if missing_sequence or missing_member_ordinals:
        incomplete_reasons.add(
            FiPromotionBatchIncompleteReason.MEMBER_TERMINAL_MISSING
        )
    expected_chain_root = expected_before_root
    chain_open = True
    failure_count = 0
    projection_residual_count = 0
    landed_before_failure = False
    mutation_event_missing_member_ordinals: set[int] = set()
    mutation_event_parity_unproven_member_ordinals: set[int] = set()
    migration_event_unproven_member_ordinals: set[int] = set()
    seen_migration_event_ids: set[str] = set()
    for sequence_ordinal in range(len(members)):
        terminal = terminal_by_sequence.get(sequence_ordinal)
        if terminal is None:
            chain_open = False
            continue
        member = member_by_ordinal[terminal.member_ordinal]
        if chain_open and terminal.before_state.snapshot_root != expected_chain_root:
            return _rejected(
                (
                    FiPromotionBatchRejectionCode.BATCH_BEFORE_MISMATCH
                    if sequence_ordinal == 0
                    else FiPromotionBatchRejectionCode.STATE_CHAIN_DISCONTINUITY
                ),
                "terminal before-state does not continue the batch state chain",
                path=f"terminals[{sequence_ordinal}].before_state.snapshot_root",
                expected=expected_chain_root,
                actual=terminal.before_state.snapshot_root,
            )
        if type(terminal) is FiPromotionApplyTerminalResidual:
            ordered_residuals.append(terminal)
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason.TERMINAL_RESIDUAL_PRESENT
            )
            chain_open = False
            continue
        occurrence = cast(FiPromotionApplyOccurrence, terminal)
        ordered_occurrences.append(occurrence)
        if occurrence.projection_residuals:
            projection_residual_count += 1
        after = occurrence.after_state
        if after is None:
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason.TERMINAL_AFTER_STATE_MISSING
            )
            chain_open = False
            failure_count += 1
            continue
        if type(after) is not ImmutableIRStateSnapshot:
            return _rejected(
                FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID,
                "terminal after-state has the wrong exact snapshot type",
                path=f"terminals[{sequence_ordinal}].after_state",
            )
        try:
            after_root = after.recompute_root()
        except (TypeError, ValueError) as error:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
                str(error) or type(error).__name__,
                path=f"terminals[{sequence_ordinal}].after_state",
            )
        if after_root != after.snapshot_root:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE,
                "terminal after-state cached root is stale",
                path=f"terminals[{sequence_ordinal}].after_state",
            )
        assessment = occurrence.assessment
        if (
            occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLIED
            and type(assessment) is FiPreApplyOccupancyAssessed
            and assessment.assessment_status
            is FiPreApplyOccupancyAssessmentStatus.COMPATIBLE
        ):
            predicted = assessment.predicted_transition
            if predicted is None:
                raise AssertionError("invariant violated: predicted is not None")
            try:
                landed_occupancy = observe_fi_section_occupancy(
                    ReplayState(ir=after.to_ir_node()),
                    assessment.target_path,
                )
            except (AttributeError, TypeError, ValueError) as error:
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .OCCUPANCY_ASSESSMENT_CONTRADICTION,
                    str(error).strip() or type(error).__name__,
                    path=f"terminals[{sequence_ordinal}].after_state",
                )
            if landed_occupancy is not predicted.to_state:
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .OCCUPANCY_ASSESSMENT_CONTRADICTION,
                    "landed target occupancy disagrees with the predicted transition",
                    path=f"terminals[{sequence_ordinal}].after_state",
                    expected=predicted.to_state.value,
                    actual=landed_occupancy.value,
                )
        if (
            occurrence.terminal_status is FiPromotionApplyTerminalStatus.NO_APPLY_PASS
            and after_root != occurrence.before_state.snapshot_root
        ):
            return _rejected(
                FiPromotionBatchRejectionCode.NO_APPLY_STATE_CHANGED,
                "NO_APPLY_PASS changed the committed state root",
                path=f"terminals[{sequence_ordinal}]",
            )
        try:
            operation_frame = occurrence.operation_frame
            mutation_boundary_frames.append(
                MutationBoundaryValidationFrame(
                    member_ordinal=member.member_ordinal,
                    apply_sequence_ordinal=occurrence.apply_sequence_ordinal,
                    subject_leaf_hash=member.member_leaf_hash,
                    subject_operation_commitment=(
                        operation_frame.closed_executable_operation_hash
                    ),
                    operation=operation_frame.legal_operation,
                    operation_projection_hash=(
                        operation_frame.legal_operation_projection_hash
                    ),
                    before_state=occurrence.before_state,
                    after_state=after,
                    strip_root_prefix=fi_mutation_boundary_strip_prefix_for_ir_diff(
                        occurrence.before_state.to_ir_node(),
                        after.to_ir_node(),
                    ),
                )
            )
        except (TypeError, ValueError) as error:
            return _rejected(
                FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH,
                str(error) or type(error).__name__,
                path=f"terminals[{sequence_ordinal}].operation_frame",
            )
        evidence = occurrence.landed_write_evidence
        state_root_changed = after_root != occurrence.before_state.snapshot_root
        try:
            expected_prior_noop_proposition = (
                build_fi_repeal_target_absent_idempotent_proposition(
                    state=ReplayState(
                        ir=occurrence.before_state.to_ir_node()
                    ),
                    rop=occurrence.resolved_op,
                    member=member,
                    resolver_record=resolver_by_member_ordinal[
                        member.member_ordinal
                    ],
                    execution_subject_root=live_subject_root,
                    apply_sequence_ordinal=(
                        occurrence.apply_sequence_ordinal
                    ),
                )
            )
        except (
            ActionReconciliationError,
            AttributeError,
            RecursionError,
            TypeError,
            ValueError,
        ) as error:
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                str(error).strip() or type(error).__name__,
                path=(
                    f"terminals[{sequence_ordinal}]"
                    ".prior_noop_proposition"
                ),
            )
        if (
            occurrence.prior_noop_proposition
            != expected_prior_noop_proposition
        ):
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                "stored prior no-op proposition does not reproduce from the "
                "live subject/member/op/resolver/before-state frame",
                path=(
                    f"terminals[{sequence_ordinal}]"
                    ".prior_noop_proposition"
                ),
            )
        if (
            expected_prior_noop_proposition is None
            and isinstance(
                repeal_target_absent_disposition := (
                    FI_TOTALIZATION_TABLE.lookup(
                        StructuralAction.REPEAL,
                        FailureClass.TARGET_ABSENT,
                    )
                ),
                NoopIdempotent,
            )
            and any(
                event.action == "repeal"
                and event.outcome == "skipped"
                and event.reason_code
                == repeal_target_absent_disposition.code
                for event in occurrence.mutation_events
            )
        ):
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                "typed idempotent repeal event has no reproducible pre-state "
                "proposition",
                path=(
                    f"terminals[{sequence_ordinal}]"
                    ".prior_noop_proposition"
                ),
            )
        has_touched_mutation_event = False
        for event_index, event in enumerate(occurrence.mutation_events):
            event_issue = _validate_mutation_event(
                event,
                expected_operation_id=member.operation_id(),
            )
            if event_issue:
                return _rejected(
                    FiPromotionBatchRejectionCode.MUTATION_EVENT_EVIDENCE_CONTRADICTION,
                    event_issue,
                    path=(
                        f"terminals[{sequence_ordinal}]"
                        f".mutation_events[{event_index}]"
                    ),
                )
            has_touched_mutation_event = (
                has_touched_mutation_event
                or bool(mutation_event_touched_paths(event))
            )
        expected_no_write_observation = None
        if type(occurrence.state_identity_changed) is bool:
            try:
                expected_no_write_observation = observe_fi_idempotent_no_write(
                    member_ordinal=member.member_ordinal,
                    subject_leaf_hash=member.member_leaf_hash,
                    resolver_binding_account_leaf_hash=(
                        occurrence.resolver_binding_account_leaf_hash
                    ),
                    assessment=occurrence.assessment,
                    resolved_op=occurrence.resolved_op,
                    operation_frame=operation_frame,
                    terminal_status=occurrence.terminal_status,
                    before_state=occurrence.before_state,
                    after_state=after,
                    state_identity_changed=occurrence.state_identity_changed,
                    landed_write_evidence=occurrence.landed_write_evidence,
                    failed_records=occurrence.failed_records,
                    mutation_events=occurrence.mutation_events,
                    migration_events=occurrence.migration_events,
                )
            except (AttributeError, RecursionError, TypeError, ValueError) as error:
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                    str(error).strip() or type(error).__name__,
                    path=(
                        f"terminals[{sequence_ordinal}]"
                        ".idempotent_no_write_observation"
                    ),
                )
        if (
            occurrence.idempotent_no_write_observation
            != expected_no_write_observation
        ):
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                "stored idempotent no-write observation does not reproduce "
                "from the exact occurrence-local typed frame",
                path=(
                    f"terminals[{sequence_ordinal}]"
                    ".idempotent_no_write_observation"
                ),
            )
        if (
            (expected_prior_noop_proposition is None)
            != (expected_no_write_observation is None)
        ):
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                "prior no-op proposition and post-apply observation must "
                "form one exact joined pair",
                path=(
                    f"terminals[{sequence_ordinal}]"
                    ".prior_noop_proposition"
                ),
            )
        if expected_no_write_observation is not None:
            no_write_assessment = occurrence.assessment
            if (
                type(no_write_assessment)
                is not FiPreApplyOccupancyNotApplicable
            ):
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                    "idempotent no-write observation requires the exact "
                    "not-applicable occupancy assessment",
                    path=f"terminals[{sequence_ordinal}].assessment",
                )
            live_resolver_record = resolver_by_member_ordinal[
                member.member_ordinal
            ]
            equivalence = no_write_assessment.target_equivalence
            prior_proposition = (
                no_write_assessment.prior_noop_proposition
            )
            if (
                equivalence is None
                or prior_proposition is None
                or prior_proposition
                != expected_prior_noop_proposition
                or prior_proposition.recompute_root()
                != prior_proposition.proposition_root
                or expected_no_write_observation
                .prior_noop_proposition_root
                != prior_proposition.proposition_root
                or live_resolver_record.binding.target_path
                != equivalence.resolver_target_path
                or equivalence.legal_target_path
                != tuple(operation_frame.legal_operation.target.path)
                or live_resolver_record.resolver_binding_account_leaf_hash
                != (
                    expected_no_write_observation
                    .resolver_binding_account_leaf_hash
                )
            ):
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                    "idempotent no-write observation does not bind the live "
                    "resolver record and its exact target path",
                    path=(
                        f"terminals[{sequence_ordinal}]"
                        ".assessment.target_equivalence"
                    ),
                )
            idempotent_no_write_observations.append(
                expected_no_write_observation
            )
        if state_root_changed and not has_touched_mutation_event:
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason.MUTATION_EVENT_EVIDENCE_MISSING
            )
            mutation_event_missing_member_ordinals.add(member.member_ordinal)
        if any(
            residual.source
            in {
                FiOccurrenceProjectionSource.MUTATION_EVENT,
                FiOccurrenceProjectionSource.MIGRATION_EVENT,
            }
            for residual in occurrence.projection_residuals
        ):
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason.EVENT_PROJECTION_RESIDUAL_PRESENT
            )
        operation_source = operation_frame.legal_operation.source
        expected_migration_source = (
            operation_source.statute_id
            if operation_source is not None and operation_source.statute_id
            else None
        )
        if occurrence.migration_events and occurrence.apply_audit is None:
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason
                .MIGRATION_EVENT_EVIDENCE_UNPROVEN
            )
            migration_event_unproven_member_ordinals.add(
                member.member_ordinal
            )
        for event_index, migration_event in enumerate(occurrence.migration_events):
            if expected_migration_source is None:
                incomplete_reasons.add(
                    FiPromotionBatchIncompleteReason
                    .MIGRATION_EVENT_EVIDENCE_UNPROVEN
                )
                migration_event_unproven_member_ordinals.add(
                    member.member_ordinal
                )
            migration_issue = _validate_migration_event_record(
                migration_event,
                expected_source_statute=expected_migration_source,
            )
            if migration_issue:
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .MIGRATION_EVENT_EVIDENCE_CONTRADICTION,
                    migration_issue,
                    path=(
                        f"terminals[{sequence_ordinal}]"
                        f".migration_events[{event_index}]"
                    ),
                )
            if migration_event.event_id in seen_migration_event_ids:
                return _rejected(
                    FiPromotionBatchRejectionCode
                    .MIGRATION_EVENT_EVIDENCE_CONTRADICTION,
                    "duplicate migration event_id in the closed apply batch",
                    path=(
                        f"terminals[{sequence_ordinal}]"
                        f".migration_events[{event_index}].event_id"
                    ),
                )
            seen_migration_event_ids.add(migration_event.event_id)
            if (
                migration_event.witness.disposition
                is FiMigrationWitnessDisposition.UNREPRESENTABLE_TYPED_RESIDUAL
            ):
                incomplete_reasons.add(
                    FiPromotionBatchIncompleteReason
                    .MIGRATION_EVENT_EVIDENCE_UNPROVEN
                )
                migration_event_unproven_member_ordinals.add(
                    member.member_ordinal
                )
        if state_root_changed and evidence is None:
            return _rejected(
                FiPromotionBatchRejectionCode.LANDED_EVIDENCE_MISSING,
                "changed terminal state has no exact landed receipt/audit pair",
                path=f"terminals[{sequence_ordinal}].landed_write_evidence",
            )
        if evidence is None and has_touched_mutation_event:
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason
                .MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN
            )
            mutation_event_parity_unproven_member_ordinals.add(
                member.member_ordinal
            )
        if evidence is None and occurrence.migration_events:
            incomplete_reasons.add(
                FiPromotionBatchIncompleteReason
                .MIGRATION_EVENT_EVIDENCE_UNPROVEN
            )
            migration_event_unproven_member_ordinals.add(
                member.member_ordinal
            )
        if evidence is not None:
            if (
                evidence.receipt.op_id != member.operation_id()
                or evidence.audit.op_id != member.operation_id()
            ):
                return _rejected(
                    FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION,
                    "landed receipt/audit op id disagrees with the subject operation",
                    path=f"terminals[{sequence_ordinal}].landed_write_evidence",
                )
            try:
                if (
                    evidence.full_tree_before is None
                    or evidence.full_tree_after is None
                ):
                    raise ValueError(
                        "landed evidence lacks the producer's exact full-tree frame"
                    )
                evidence_before = ImmutableIRStateSnapshot(
                    exclusively_owned_root=evidence.full_tree_before
                )
                evidence_after = ImmutableIRStateSnapshot(
                    exclusively_owned_root=evidence.full_tree_after
                )
                if (
                    evidence_before.snapshot_root
                    != occurrence.before_state.snapshot_root
                    or evidence_after.snapshot_root != after.snapshot_root
                ):
                    raise ValueError(
                        "landed evidence full-tree frame disagrees with terminal snapshots"
                    )
                rebuilt_audit = build_observed_write_audit(
                    evidence.full_tree_before,
                    evidence.full_tree_after,
                    evidence.receipt,
                )
                if rebuilt_audit != evidence.audit:
                    exact = evidence.exact_target_state
                    if (
                        exact is None
                        or exact.before_node is None
                        or exact.after_node is None
                        or evidence.audit.observed_changed_paths != (exact.path,)
                        or exact.path not in evidence.receipt.declared_footprint()
                        or _resolve_canonical_receipt_path(
                            evidence.full_tree_before,
                            exact.path,
                        )
                        is not exact.before_node
                        or _resolve_canonical_receipt_path(
                            evidence.full_tree_after,
                            exact.path,
                        )
                        is not exact.after_node
                    ):
                        raise ValueError(
                            "stored observed-write audit has no exact-target reconstruction"
                        )
                    exact_hash_key = receipt_address_string(exact.path)
                    receipt = evidence.receipt
                    if (
                        receipt.action != "replace"
                        or receipt.created_paths
                        or receipt.replaced_paths != (exact.path,)
                        or receipt.removed_paths
                        or receipt.consumed_paths
                        or receipt.renumbered_paths
                        or receipt.placeholder_created_paths
                        or receipt.placeholder_consumed_paths
                        or dict(receipt.pre_hashes)
                        != {
                            exact_hash_key: structural_subtree_hash(
                                exact.before_node
                            )
                        }
                        or dict(receipt.post_hashes)
                        != {
                            exact_hash_key: structural_subtree_hash(
                                exact.after_node
                            )
                        }
                    ):
                        raise ValueError(
                            "exact-target audit reconstruction requires an "
                            "authentic whole-replace receipt"
                        )
                    outside_equal, exempt_pair_count = (
                        _equal_outside_exact_replaced_pair(
                            evidence.full_tree_before,
                            evidence.full_tree_after,
                            exempt_before=exact.before_node,
                            exempt_after=exact.after_node,
                        )
                    )
                    if (
                        not outside_equal
                        or exempt_pair_count != 1
                        or exact.before_node == exact.after_node
                    ):
                        raise ValueError(
                            "exact-target audit reconstruction found another tree difference"
                        )
                    rebuilt_audit = build_observed_write_audit(
                        evidence.full_tree_before,
                        evidence.full_tree_after,
                        evidence.receipt,
                        observed_paths=(exact.path,),
                    )
            except (TypeError, ValueError) as error:
                return _rejected(
                    FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION,
                    str(error) or type(error).__name__,
                    path=f"terminals[{sequence_ordinal}].landed_write_evidence",
                )
            if rebuilt_audit != evidence.audit:
                return _rejected(
                    FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION,
                    "stored observed-write audit disagrees with independent reconstruction",
                    path=f"terminals[{sequence_ordinal}].landed_write_evidence.audit",
                )
            if (
                rebuilt_audit.audit_status == "violation"
                or not _mutation_events_cover_receipt(
                    occurrence.mutation_events,
                    evidence.receipt,
                )
            ):
                incomplete_reasons.add(
                    FiPromotionBatchIncompleteReason
                    .MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN
                )
                mutation_event_parity_unproven_member_ordinals.add(
                    member.member_ordinal
                )
            if occurrence.migration_events and (
                rebuilt_audit.audit_status == "violation"
                or not _migration_events_cover_receipt(
                    occurrence.migration_events,
                    evidence.receipt,
                )
            ):
                incomplete_reasons.add(
                    FiPromotionBatchIncompleteReason
                    .MIGRATION_EVENT_EVIDENCE_UNPROVEN
                )
                migration_event_unproven_member_ordinals.add(
                    member.member_ordinal
                )
            receipt_ordinal = len(receipt_records)
            try:
                receipt_record = WriteReceiptAccountRecord(
                    member_ordinal=member.member_ordinal,
                    receipt_ordinal=receipt_ordinal,
                    subject_leaf_hash=member.member_leaf_hash,
                    receipt=evidence.receipt,
                )
                audit_record = ObservedWriteAuditAccountRecord(
                    member_ordinal=member.member_ordinal,
                    receipt_ordinal=receipt_ordinal,
                    subject_leaf_hash=member.member_leaf_hash,
                    audit=evidence.audit,
                )
                if occurrence.after_state is None:
                    raise AssertionError("invariant violated: occurrence.after_state is not None")
                receipt_records.append(receipt_record)
                audit_records.append(audit_record)
                landed_frames.append(
                    LandedWriteValidationFrame(
                        receipt=receipt_record,
                        audit=audit_record,
                        before_state=occurrence.before_state,
                        after_state=occurrence.after_state,
                    )
                )
            except (TypeError, ValueError) as error:
                return _rejected(
                    FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION,
                    str(error) or type(error).__name__,
                    path=f"terminals[{sequence_ordinal}].landed_write_evidence",
                )
            landed_before_failure = True
        if occurrence.terminal_status in {
            FiPromotionApplyTerminalStatus.APPLY_FAILED,
            FiPromotionApplyTerminalStatus.APPLY_EXCEPTION,
        }:
            failure_count += 1
        expected_chain_root = after_root

    owned_count = 0
    residual_count = 0
    violation_count = 0
    for sequence_ordinal in range(len(members)):
        terminal = terminal_by_sequence.get(sequence_ordinal)
        if terminal is None or type(terminal) is FiPromotionApplyTerminalResidual:
            residual_count += 1
            continue
        occurrence = cast(FiPromotionApplyOccurrence, terminal)
        if occurrence.after_state is None:
            residual_count += 1
        elif occurrence.terminal_status in {
            FiPromotionApplyTerminalStatus.APPLY_FAILED,
            FiPromotionApplyTerminalStatus.APPLY_EXCEPTION,
        } or (
            type(occurrence.assessment) is FiPreApplyOccupancyAssessed
            and occurrence.assessment.assessment_status
            is FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
        ):
            violation_count += 1
        elif occurrence.member_ordinal in (
            mutation_event_missing_member_ordinals
            | mutation_event_parity_unproven_member_ordinals
            | migration_event_unproven_member_ordinals
        ):
            residual_count += 1
        elif (
            occurrence.projection_residuals
            or type(occurrence.assessment) is FiPreApplyOccupancyUnresolved
        ):
            residual_count += 1
        else:
            owned_count += 1
    coverage = CoverageCertificate(
        unit=_COVERAGE_UNIT,
        total=len(members),
        owned=owned_count,
        benign=0,
        residual=residual_count,
        violation=violation_count,
        totality_claimed=True,
    )
    if incomplete_reasons:
        return FiPromotionApplyBatchIncomplete(
            execution_subject_root=live_subject_root,
            ordered_occurrences=tuple(ordered_occurrences),
            terminal_residuals=tuple(ordered_residuals),
            missing_member_ordinals=missing_member_ordinals,
            missing_sequence_ordinals=missing_sequence,
            reasons=tuple(sorted(incomplete_reasons, key=lambda reason: reason.value)),
            coverage=coverage,
        )
    all_applied = all(
        occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLIED
        for occurrence in ordered_occurrences
    )
    if failure_count:
        execution_status = FiPromotionBatchExecutionStatus.NON_APPLIED_TERMINAL_ACCOUNTED
    elif projection_residual_count:
        execution_status = FiPromotionBatchExecutionStatus.PROJECTION_RESIDUAL_ACCOUNTED
    elif not all_applied:
        execution_status = FiPromotionBatchExecutionStatus.CLEAN_TERMINALS_ACCOUNTED
    else:
        execution_status = FiPromotionBatchExecutionStatus.ALL_MEMBERS_APPLIED
    if execution_subject.kind is SubjectKind.SINGLE:
        atomic_status = FiPromotionBatchAtomicStatus.NOT_APPLICABLE
    elif not all_applied and landed_before_failure:
        atomic_status = FiPromotionBatchAtomicStatus.PARTIAL_LANDING_OBSERVED
    else:
        atomic_status = FiPromotionBatchAtomicStatus.ALL_MEMBERS_SEQUENTIALLY_ACCOUNTED
    finding_projections = []
    try:
        for occurrence in ordered_occurrences:
            finding_projections.extend(
                capture_finding_account_projection(finding)
                for finding in occurrence.findings
            )
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return _rejected(
            FiPromotionBatchRejectionCode.FINDING_ACCOUNT_CONTRADICTION,
            str(error).strip() or type(error).__name__,
            path="ordered_occurrences.findings",
        )
    finding_hashes = tuple(
        projection.finding_leaf_hash for projection in finding_projections
    )
    if len(finding_hashes) != len(set(finding_hashes)):
        return _rejected(
            FiPromotionBatchRejectionCode.FINDING_ACCOUNT_CONTRADICTION,
            "occurrence findings contain duplicate account-set leaf identities",
            path="ordered_occurrences.findings",
        )
    finding_projections.sort(key=lambda projection: projection.finding_leaf_hash)
    findings = tuple(projection.finding for projection in finding_projections)
    occupancy_proofs: list[OccupancyProofRecord] = []
    for index, occurrence in enumerate(ordered_occurrences):
        try:
            proof = _occupancy_proof_for_occurrence(occurrence)
        except (TypeError, ValueError) as error:
            return _rejected(
                FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION,
                str(error).strip() or type(error).__name__,
                path=f"terminals[{index}].assessment",
            )
        if proof is not None:
            occupancy_proofs.append(proof)
    occupancy_proofs.sort(key=lambda proof: proof.member_ordinal)
    mutation_boundary_proofs: list[MutationBoundaryProofAccountRecord] = []
    for index, frame in enumerate(mutation_boundary_frames):
        try:
            member = member_by_ordinal[frame.member_ordinal]
            proof = build_per_op_transition_boundary_proof(
                before=frame.before_state.to_ir_node(),
                after=frame.after_state.to_ir_node(),
                before_state_root=frame.before_state.snapshot_root,
                after_state_root=frame.after_state.snapshot_root,
                operation=frame.operation,
                operation_id=frame.operation.op_id,
                operation_projection_hash=frame.operation_projection_hash,
                jurisdiction=member.candidate_claim.jurisdiction,
                strip_root_prefix=frame.strip_root_prefix,
            )
            if proof.boundary_proof_status != "proved":
                raise ValueError("mutation-boundary proof is not proved")
            mutation_boundary_proofs.append(
                MutationBoundaryProofAccountRecord(
                    member_ordinal=member.member_ordinal,
                    apply_sequence_ordinal=frame.apply_sequence_ordinal,
                    subject_leaf_hash=member.member_leaf_hash,
                    proof=proof,
                )
            )
        except (
            AttributeError,
            KeyError,
            RecursionError,
            TypeError,
            ValueError,
        ) as error:
            return _rejected(
                FiPromotionBatchRejectionCode.MUTATION_BOUNDARY_PROOF_CONTRADICTION,
                str(error).strip() or type(error).__name__,
                path=f"mutation_boundary_evidence.frames[{index}]",
            )
    proof_by_occurrence = {
        (record.member_ordinal, record.apply_sequence_ordinal): record
        for record in mutation_boundary_proofs
    }
    occurrence_by_member = {
        occurrence.member_ordinal: occurrence
        for occurrence in ordered_occurrences
    }
    for observation_index, observation in enumerate(
        idempotent_no_write_observations
    ):
        occurrence = occurrence_by_member.get(observation.member_ordinal)
        record = (
            proof_by_occurrence.get(
                (
                    observation.member_ordinal,
                    occurrence.apply_sequence_ordinal,
                )
            )
            if occurrence is not None
            else None
        )
        if occurrence is None or record is None:
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                "idempotent no-write observation has no independently "
                "generated mutation-boundary proof record",
                path=(
                    "idempotent_no_write_observations"
                    f"[{observation_index}]"
                ),
            )
        try:
            before_ir = occurrence.before_state.to_ir_node()
            after_ir = cast(
                ImmutableIRStateSnapshot,
                occurrence.after_state,
            ).to_ir_node()
            rebuilt_proof = build_per_op_transition_boundary_proof(
                before=before_ir,
                after=after_ir,
                before_state_root=observation.before_state_root,
                after_state_root=observation.after_state_root,
                operation=occurrence.operation_frame.legal_operation,
                operation_id=occurrence.operation_frame.legal_operation.op_id,
                operation_projection_hash=(
                    observation.legal_operation_projection_hash
                ),
                jurisdiction=member_by_ordinal[
                    observation.member_ordinal
                ].candidate_claim.jurisdiction,
                strip_root_prefix=fi_mutation_boundary_strip_prefix_for_ir_diff(
                    before_ir,
                    after_ir,
                ),
            )
        except (
            AttributeError,
            KeyError,
            RecursionError,
            TypeError,
            ValueError,
        ) as error:
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                str(error).strip() or type(error).__name__,
                path=(
                    "idempotent_no_write_observations"
                    f"[{observation_index}]"
                ),
            )
        proof = record.proof
        if (
            record.member_ordinal != observation.member_ordinal
            or record.subject_leaf_hash != observation.subject_leaf_hash
            or proof != rebuilt_proof
            or proof.operation_id
            != occurrence.operation_frame.legal_operation.op_id
            or proof.action != observation.action.value
            or proof.boundary_proof_status != "proved"
            or proof.changed_paths
            or proof.covered_changed_paths
            or proof.unexplained_changed_paths
        ):
            return _rejected(
                FiPromotionBatchRejectionCode
                .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION,
                "idempotent no-write observation disagrees with its "
                "independently generated zero-diff mutation-boundary proof",
                path=(
                    "idempotent_no_write_observations"
                    f"[{observation_index}]"
                ),
            )
    return FiPromotionApplyBatchClosed(
        execution_subject_root=live_subject_root,
        ordered_occurrences=tuple(ordered_occurrences),
        batch_before=expected_batch_before,
        batch_after=cast(ImmutableIRStateSnapshot, ordered_occurrences[-1].after_state),
        write_receipts=tuple(receipt_records),
        write_audits=tuple(audit_records),
        landed_evidence=AccountLocalLandedEvidence(frames=tuple(landed_frames)),
        mutation_boundary_evidence=AccountLocalMutationBoundaryEvidence(
            frames=tuple(mutation_boundary_frames)
        ),
        mutation_boundary_proofs=tuple(mutation_boundary_proofs),
        idempotent_no_write_observations=tuple(
            idempotent_no_write_observations
        ),
        findings=findings,
        occupancy_proofs=tuple(occupancy_proofs),
        accepted_items=accepted_items,
        coverage=coverage,
        execution_status=execution_status,
        atomic_status=atomic_status,
    )


def finalize_fi_promotion_transition_preflight(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    selection: TransitionSelectionCoordinates,
    occurrence_population: AccountLocalSubjectPopulation,
    resolver_evidence: AccountLocalResolverEvidence,
    closed_batch: FiPromotionApplyBatchClosed,
) -> FiPromotionTransitionPreflightResult:
    """Run the FI adapter proof immediately around neutral account preflight.

    The result intentionally remains rejection-only.  Only the neutral
    An exact core-check receipt may advance, and only after two equal fresh
    reconstructions around the core verifier.
    """

    if type(execution_subject) is not ExecutionSubjectDescriptor:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "execution subject has the wrong exact carrier type",
            path="execution_subject",
        )
    if type(closed_batch) is not FiPromotionApplyBatchClosed:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "closed batch has the wrong exact carrier type",
            path="closed_batch",
        )
    try:
        live_subject_root = execution_subject.recompute_root()
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.SUBJECT_ROOT_STALE,
            str(error).strip() or type(error).__name__,
            path="execution_subject",
        )
    if (
        live_subject_root != execution_subject.execution_subject_root
        or closed_batch.execution_subject_root != live_subject_root
    ):
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.SUBJECT_ROOT_STALE,
            "closed FI batch does not bind the live execution-subject root",
            path="closed_batch.execution_subject_root",
            expected=live_subject_root,
            actual=closed_batch.execution_subject_root,
        )

    first: FiPromotionApplyBatchResult | None = None
    try:
        first = finalize_fi_promotion_apply_batch(
            execution_subject=execution_subject,
            occurrence_population=occurrence_population,
            resolver_evidence=resolver_evidence,
            expected_batch_before=closed_batch.batch_before,
            occurrences=closed_batch.ordered_occurrences,
            terminal_residuals=(),
        )
        if (
            type(first) is FiPromotionApplyBatchRejected
            and first.code
            is FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
        ):
            return _transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID,
                first.diagnostic,
                path=first.carrier_path,
                expected=first.expected,
                actual=first.actual,
            )
        first_matches_supplied = (
            type(first) is FiPromotionApplyBatchClosed and first == closed_batch
        )
    except (AttributeError, RecursionError, TypeError, ValueError):
        first_matches_supplied = False
    if not first_matches_supplied:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN,
            "fresh FI batch reconstruction did not exactly reproduce the supplied batch",
            path="closed_batch",
        )
    if type(first) is not FiPromotionApplyBatchClosed:
        raise AssertionError("invariant violated: type(first) is FiPromotionApplyBatchClosed")
    for occurrence_index, occurrence in enumerate(first.ordered_occurrences):
        if (
            occurrence.terminal_status
            is FiPromotionApplyTerminalStatus.NO_APPLY_PASS
            and type(occurrence.idempotent_no_write_observation)
            is not FiIdempotentNoWriteObserved
        ):
            return _transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE,
                "FI NO_APPLY_PASS lacks the exact independently reconstructed "
                "idempotent no-write observation",
                path=(
                    f"closed_batch.ordered_occurrences[{occurrence_index}]"
                    ".terminal_status"
                ),
            )
        migration_path = (
            f"closed_batch.ordered_occurrences[{occurrence_index}]"
            ".migration_events"
        )
        if occurrence.migration_events != ():
            return _transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_SOURCE_WITNESS_UNAVAILABLE,
                "FI migration account cannot resolve an exact source-witness "
                "record leaf or registered witness normalization",
                path=f"{migration_path}[0]",
            )
    try:
        authorized_noops = _authorized_noops_for_closed_batch(
            first,
            resolver_evidence,
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE,
            str(error).strip() or type(error).__name__,
            path="closed_batch.ordered_occurrences",
        )
    core_result = preflight_transition_account_inputs(
        execution_subject=execution_subject,
        transition_context=transition_context,
        before_state=first.batch_before,
        after_state=first.batch_after,
        selection=selection,
        occurrence_population=occurrence_population,
        resolver_evidence=resolver_evidence,
        landed_evidence=first.landed_evidence,
        write_receipts=first.write_receipts,
        write_audits=first.write_audits,
        mutation_boundary_evidence=first.mutation_boundary_evidence,
        mutation_boundary_proofs=first.mutation_boundary_proofs,
        findings=first.findings,
        migrations=(),
        authorized_noops=authorized_noops,
        occupancy_proofs=first.occupancy_proofs,
        accepted_items=first.accepted_items,
        coverage=first.coverage,
    )
    if type(core_result) is TransitionAccountPreflightResult:
        return core_result
    if type(core_result) is not CoreTransitionAccountChecksPassed:
        raise AssertionError("invariant violated: type(core_result) is CoreTransitionAccountChecksPassed")
    try:
        second = finalize_fi_promotion_apply_batch(
            execution_subject=execution_subject,
            occurrence_population=occurrence_population,
            resolver_evidence=resolver_evidence,
            expected_batch_before=closed_batch.batch_before,
            occurrences=closed_batch.ordered_occurrences,
            terminal_residuals=(),
        )
        second_matches_first = (
            type(second) is FiPromotionApplyBatchClosed and second == first
        )
    except (AttributeError, RecursionError, TypeError, ValueError):
        second_matches_first = False
    if not second_matches_first:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT,
            "FI batch reconstruction changed across neutral preflight",
            path="closed_batch",
        )
    return FiTransitionAccountPreflightChecked(
        core_checks=core_result,
        execution_subject=execution_subject,
        resolver_evidence=resolver_evidence,
        authorized_noops=authorized_noops,
        noop_occurrences=tuple(
            occurrence
            for occurrence in first.ordered_occurrences
            if occurrence.terminal_status
            is FiPromotionApplyTerminalStatus.NO_APPLY_PASS
        ),
    )


def validate_fi_promotion_transition_account_rc0(
    *,
    execution_subject: ExecutionSubjectDescriptor,
    transition_context: TransitionContextDescriptorV2,
    selection: TransitionSelectionCoordinates,
    occurrence_population: AccountLocalSubjectPopulation,
    resolver_evidence: AccountLocalResolverEvidence,
    closed_batch: FiPromotionApplyBatchClosed,
    validation_profile_id: str,
) -> FiPromotionTransitionQualificationResult:
    """Qualify one live FI closed batch under one explicit neutral profile.

    This is a thin composition over the maintained FI reconstruction seam and
    core RC0 validator.  It does not infer a profile from subject shape, retry
    another profile, authorize publication, or claim atomic commit.  Delete it
    when the production transition runner returns the neutral validation result
    directly; stop if qualification needs a second apply implementation.
    """

    if (
        type(validation_profile_id) is not str
        or not validation_profile_id
        or validation_profile_id != validation_profile_id.strip()
        or validation_profile_id != nfc(validation_profile_id)
        or len(validation_profile_id) > 400
    ):
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID,
            "validation_profile_id must be exact bounded canonical NFC text",
            path="validation_profile_id",
        )
    profile_id = validation_profile_id
    checked = finalize_fi_promotion_transition_preflight(
        execution_subject=execution_subject,
        transition_context=transition_context,
        selection=selection,
        occurrence_population=occurrence_population,
        resolver_evidence=resolver_evidence,
        closed_batch=closed_batch,
    )
    if type(checked) is TransitionAccountPreflightResult:
        return checked
    if type(checked) is not FiTransitionAccountPreflightChecked:
        raise AssertionError("invariant violated: type(checked) is FiTransitionAccountPreflightChecked")
    if (
        profile_id
        == FI_TRANSITION_ACCOUNT_SINGLETON_AUTHORIZED_NOOP_PROFILE_RC0
    ):
        try:
            return FiAuthorizedNoOpTransitionAccountQualificationRC0(
                preflight=checked,
            )
        except (AttributeError, TypeError, ValueError) as error:
            return _transition_preflight_rejected(
                TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE,
                str(error).strip() or type(error).__name__,
                path="closed_batch.ordered_occurrences",
            )
    try:
        authorized_noops = _authorized_noops_for_closed_batch(
            closed_batch,
            resolver_evidence,
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE,
            str(error).strip() or type(error).__name__,
            path="closed_batch.ordered_occurrences",
        )
    result = validate_transition_account_rc0(
        execution_subject=execution_subject,
        transition_context=transition_context,
        before_state=closed_batch.batch_before,
        after_state=closed_batch.batch_after,
        selection=selection,
        occurrence_population=occurrence_population,
        resolver_evidence=resolver_evidence,
        landed_evidence=closed_batch.landed_evidence,
        write_receipts=closed_batch.write_receipts,
        write_audits=closed_batch.write_audits,
        mutation_boundary_evidence=closed_batch.mutation_boundary_evidence,
        mutation_boundary_proofs=closed_batch.mutation_boundary_proofs,
        findings=closed_batch.findings,
        migrations=(),
        authorized_noops=authorized_noops,
        occupancy_proofs=closed_batch.occupancy_proofs,
        accepted_items=closed_batch.accepted_items,
        coverage=closed_batch.coverage,
        validation_profile_id=profile_id,
    )
    if (
        result.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
        and result.account != checked.core_checks.provisional_account_value()
    ):
        return _transition_preflight_rejected(
            TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT,
            "FI qualification and its preceding live preflight produced "
            "different neutral transition accounts",
            path="transition_account",
        )
    return result


__all__ = [
    "FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX",
    "FI_TRANSITION_ACCOUNT_SINGLETON_AUTHORIZED_NOOP_PROFILE_RC0",
    "FiPromotionApplyBatchClosed",
    "FiPromotionApplyBatchIncomplete",
    "FiPromotionApplyBatchRejected",
    "FiPromotionApplyBatchResult",
    "FiPromotionTransitionPreflightResult",
    "FiPromotionTransitionQualificationResult",
    "FiAuthorizedNoOpQualificationStatus",
    "FiAuthorizedNoOpTransitionAccountQualificationRC0",
    "FiTransitionAccountPreflightChecked",
    "FiPromotionBatchAtomicStatus",
    "FiPromotionBatchDisposition",
    "FiPromotionBatchExecutionStatus",
    "FiPromotionBatchIncompleteReason",
    "FiPromotionBatchRejectionCode",
    "finalize_fi_promotion_apply_batch",
    "finalize_fi_promotion_transition_preflight",
    "validate_fi_promotion_transition_account_rc0",
]
