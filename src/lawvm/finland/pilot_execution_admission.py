"""Exact-head process-local admission for the pinned FI pilot.

This is the smallest operational local-builder boundary after the verified
dry run.  One externally created owner holds a detached namespace head,
reserves that exact ABA-safe head, performs one isolated third apply through
the maintained FI shadow executor, and compares the complete checked
transition content with both verified expectations.  The S7 combined
operation may then replace that isolated head by one prebuilt immutable head
with a single reference assignment under the same lock.

AGENTS.md §2.6a lifecycle: stop at this single-operation, all-write,
no-migration/no-noop attempt.  Bank exact-head admission and the mechanics of
one isolated process-local namespace-head swap.  This is not an authorized
legal-state replay commit: no dossier-bound execution permit, publication,
history, timeline, PIT, or current-reliance claim exists.  Do not return a
lease or build a registry, ledger, serializer, nonce, grant, or portable schema
around this boundary.  Replace the FI-local owner only when a shared
state-store shape has survived heterogeneous frontend falsification.
"""

from dataclasses import dataclass, is_dataclass
from enum import StrEnum
import hashlib
from threading import RLock
from typing import ClassVar, TypeAlias

from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.mutation_accounting import MutationAccountingResult
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedStateCheckpointV2,
    PinnedStateCheckpointMatchStatus,
    StableCaptureBoundary,
    compare_pinned_state_checkpoints_exactly,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_hash,
    content_address,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.dossier import (
    PromotionDossier,
    validate_first_link_bindings,
)
from lawvm.core.promotion_chain_carriers.types import (
    AdjudicationStatus,
    DryRunStatus,
    ProofCheckStatus,
    ResidualDispositionStatus,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    MutationBoundaryProofAccountRecord,
    WriteReceiptAccountRecord,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    TransitionAccountPreflightResult,
)
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.execution_subject_adapter import fi_composite_operation_projection
from lawvm.finland.promotion_apply_occurrence import (
    FiFailedApplyRecord,
    FiMigrationEventRecord,
    FiMigrationWitnessRecord,
)
from lawvm.finland.replay_findings import (
    _serialize_apply_mutation_event,
    _serialize_mutation_accounting_result,
)
from lawvm.finland.pilot_repeated_shadow import (
    FiPilotDryRunTransitionVerified,
    _build_fi_pilot_shadow_request,
    _fi_pilot_transition_inputs,
    _fi_pilot_residual_dispositions,
    _fi_pilot_temporal_selection_proof_root,
    project_fi_pilot_promotion_dossier,
)
from lawvm.finland.pilot_validation_traversal import (
    deduplicate_nested_validation,
    validation_traversal_boundary,
)
from lawvm.finland.promotion_apply_batch import (
    FiPromotionApplyBatchClosed,
    FiTransitionAccountPreflightChecked,
    finalize_fi_promotion_transition_preflight,
)
from lawvm.finland.promotion_shadow_batch import (
    FiPromotionShadowRequest,
    FiPromotionShadowDisposition,
    FiPromotionShadowExecuted,
    FiPromotionShadowResult,
    run_fi_promotion_shadow_batch,
    validate_fi_promotion_shadow_candidate,
)
from lawvm.finland.statute import StatuteContext
from lawvm.substrate.canonical_json import nfc

FI_PILOT_LOCAL_ADMISSION_POLICY_ID = (
    "fi.2000_1021.process_local_exact_head_admission.v0"
)

_MATCHED_SEAL = object()
_COMMITTED_SEAL = object()
_MAIN_FOLD_PREPARATION_SEAL = object()
_MAIN_FOLD_PUBLICATION_SEAL = object()

FI_PILOT_MAIN_FOLD_PUBLICATION_RULE_ID = (
    "fi.2000_1021.main_fold_exact_terminal_publication.v0"
)

class FiPilotLocalAdmissionRejectionCode(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INPUT_INVALID = "input_invalid"
    UPSTREAM_VERIFICATION_REJECTED = "upstream_verification_rejected"
    PROMOTION_DOSSIER_REJECTED = "promotion_dossier_rejected"
    HEAD_BUSY = "head_busy"
    HEAD_MISMATCH = "head_mismatch"
    EXECUTION_NOT_COMPLETE = "execution_not_complete"
    ACCOUNT_CHECK_REJECTED = "account_check_rejected"
    EXPECTED_ACTUAL_MISMATCH = "expected_actual_mismatch"


class FiPilotLocalCommitRejectionCode(StrEnum):
    DOSSIER_UNRESOLVED = "dossier_unresolved"
    SUCCESSOR_REJECTED = "successor_rejected"
    HEAD_CHANGED_BEFORE_SWAP = "head_changed_before_swap"


@dataclass(frozen=True, slots=True)
class FiPilotLocalAdmissionRejected:
    code: FiPilotLocalAdmissionRejectionCode
    diagnostic: str
    head_checkpoint_id: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    commits_state: ClassVar[bool] = False
    proves_exact_head_admission: ClassVar[bool] = False
    proves_atomic_process_local_namespace_head_swap: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPilotLocalAdmissionRejectionCode:
            raise TypeError("code must be a registered FI pilot admission rejection")
        if (
            type(self.diagnostic) is not str
            or not self.diagnostic
            or self.diagnostic != self.diagnostic.strip()
            or self.diagnostic != nfc(self.diagnostic)
            or len(self.diagnostic) > 400
        ):
            raise ValueError("diagnostic must be bounded canonical NFC text")
        if self.head_checkpoint_id and not is_content_hash(
            self.head_checkpoint_id
        ):
            raise ValueError(
                "head_checkpoint_id must be empty or a canonical content hash"
            )


@dataclass(frozen=True, slots=True)
class FiPilotLocalCommitRejected:
    """Typed post-admission failure; the isolated owner was not advanced."""

    code: FiPilotLocalCommitRejectionCode
    diagnostic: str
    admitted_attempt: FiPilotAdmittedTransitionMatched
    head_checkpoint_id: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    commits_state: ClassVar[bool] = False
    proves_atomic_process_local_namespace_head_swap: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPilotLocalCommitRejectionCode:
            raise TypeError("code must be a registered FI pilot commit rejection")
        if type(self.admitted_attempt) is not FiPilotAdmittedTransitionMatched:
            raise TypeError(
                "admitted_attempt must retain the exact successful admission"
            )
        self.admitted_attempt.recompute_validation()
        if (
            type(self.diagnostic) is not str
            or not self.diagnostic
            or self.diagnostic != self.diagnostic.strip()
            or self.diagnostic != nfc(self.diagnostic)
            or len(self.diagnostic) > 400
        ):
            raise ValueError("diagnostic must be bounded canonical NFC text")
        if (
            not is_content_hash(self.head_checkpoint_id)
            or self.head_checkpoint_id
            != self.admitted_attempt.head_before_checkpoint_id
        ):
            raise ValueError(
                "post-admission rejection must retain the admitted exact head"
            )


@dataclass(frozen=True, slots=True, init=False)
class FiPilotAdmittedTransitionMatched:
    """Inert process-local receipt for one completed admitted attempt."""

    verification: FiPilotDryRunTransitionVerified
    promotion_dossier: PromotionDossier
    head_before_checkpoint_id: str
    head_after_checkpoint_id: str
    head_generation: int
    parent_checkpoint_id: str
    actual_result: FiPromotionShadowExecuted
    actual_checks: FiTransitionAccountPreflightChecked

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    commits_state: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    emits_portable_admission_proof: ClassVar[bool] = False
    proves_exact_head_admission: ClassVar[bool] = True
    proves_isolated_attempt: ClassVar[bool] = True
    proves_expected_actual_checked_content_equality: ClassVar[bool] = True
    proves_main_fold_authorized: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False
    proves_timeline: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False
    proves_current_reliance: ClassVar[bool] = False
    policy_id: ClassVar[str] = FI_PILOT_LOCAL_ADMISSION_POLICY_ID

    def __init__(
        self,
        *,
        verification: FiPilotDryRunTransitionVerified,
        promotion_dossier: PromotionDossier,
        head_before_checkpoint_id: str,
        head_after_checkpoint_id: str,
        head_generation: int,
        parent_checkpoint_id: str,
        actual_result: FiPromotionShadowExecuted,
        actual_checks: FiTransitionAccountPreflightChecked,
        _seal: object,
    ) -> None:
        if _seal is not _MATCHED_SEAL:
            raise TypeError(
                "matched FI pilot admission results are created only by the "
                "process-local namespace owner"
            )
        object.__setattr__(self, "verification", verification)
        object.__setattr__(self, "promotion_dossier", promotion_dossier)
        object.__setattr__(
            self, "head_before_checkpoint_id", head_before_checkpoint_id
        )
        object.__setattr__(
            self, "head_after_checkpoint_id", head_after_checkpoint_id
        )
        object.__setattr__(self, "head_generation", head_generation)
        object.__setattr__(self, "parent_checkpoint_id", parent_checkpoint_id)
        object.__setattr__(self, "actual_result", actual_result)
        object.__setattr__(self, "actual_checks", actual_checks)
        self.recompute_validation()

    @deduplicate_nested_validation
    def recompute_validation(self) -> None:
        if type(self.verification) is not FiPilotDryRunTransitionVerified:
            raise TypeError(
                "verification must be exactly FiPilotDryRunTransitionVerified"
            )
        self.verification.recompute_validation()
        live_dossier = _validated_admission_promotion_dossier(self.verification)
        if type(live_dossier) is FiPilotLocalAdmissionRejected:
            raise ValueError(
                "admitted attempt no longer has a complete phase-admissible dossier"
            )
        if (
            type(self.promotion_dossier) is not PromotionDossier
            or self.promotion_dossier != live_dossier
            or self.promotion_dossier.recompute_root()
            != self.promotion_dossier.promotion_dossier_root
        ):
            raise ValueError(
                "admitted attempt promotion dossier differs from the live chain"
            )
        expected_checkpoint = self.verification.transition_context.checkpoint
        if (
            not is_content_hash(self.head_before_checkpoint_id)
            or self.head_before_checkpoint_id != self.head_after_checkpoint_id
        ):
            raise ValueError(
                "admitted attempt requires one unchanged exact namespace head"
            )
        if (
            self.head_before_checkpoint_id != expected_checkpoint.checkpoint_id
            or self.head_generation != expected_checkpoint.head_generation
            or self.parent_checkpoint_id
            != expected_checkpoint.parent_checkpoint_id
        ):
            raise ValueError(
                "admitted attempt head coordinates differ from the verified checkpoint"
            )
        if type(self.head_generation) is not int or self.head_generation < 0:
            raise TypeError("head_generation must be an exact non-negative int")
        if type(self.parent_checkpoint_id) is not str:
            raise TypeError("parent_checkpoint_id must be exactly str")
        if self.head_generation == 0 and self.parent_checkpoint_id:
            raise ValueError("generation zero cannot name a parent checkpoint")
        if self.head_generation > 0 and not is_content_hash(
            self.parent_checkpoint_id
        ):
            raise ValueError(
                "positive generation requires a parent checkpoint content hash"
            )
        if type(self.actual_result) is not FiPromotionShadowExecuted:
            raise TypeError("actual_result must be exactly FiPromotionShadowExecuted")
        if type(self.actual_checks) is not FiTransitionAccountPreflightChecked:
            raise TypeError(
                "actual_checks must be exactly FiTransitionAccountPreflightChecked"
            )
        validate_fi_promotion_shadow_candidate(self.actual_result)
        agreement = self.verification.agreement
        if (
            self.actual_result is agreement.first_result
            or self.actual_result is agreement.second_result
            or self.actual_result.starting_snapshot
            is agreement.first_result.starting_snapshot
            or self.actual_result.starting_snapshot
            is agreement.second_result.starting_snapshot
            or self.actual_result.batch_result
            is agreement.first_result.batch_result
            or self.actual_result.batch_result
            is agreement.second_result.batch_result
            or self.actual_result.candidate_snapshot
            is agreement.first_result.candidate_snapshot
            or self.actual_result.candidate_snapshot
            is agreement.second_result.candidate_snapshot
            or self.actual_result.disposition
            is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
            or type(self.actual_result.batch_result)
            is not FiPromotionApplyBatchClosed
            or self.actual_result.environment
            != agreement.first_result.environment
            or self.actual_result.starting_snapshot.snapshot_root
            != self.verification.transition_context.checkpoint.before_state_snapshot_root
        ):
            raise ValueError(
                "actual attempt is not a distinct complete execution under the "
                "verified FI environment and exact head"
            )
        inputs = _fi_pilot_transition_inputs(agreement.upstream_join)
        live_checks = finalize_fi_promotion_transition_preflight(
            execution_subject=inputs.execution_subject,
            transition_context=self.verification.transition_context,
            selection=self.verification.selection,
            occurrence_population=inputs.occurrence_population,
            resolver_evidence=inputs.resolver_evidence,
            closed_batch=self.actual_result.batch_result,
        )
        if type(live_checks) is TransitionAccountPreflightResult:
            raise ValueError("actual attempt no longer passes transition preflight")
        if (
            live_checks != self.actual_checks
            or self.actual_checks != self.verification.first_checks
            or self.actual_checks != self.verification.second_checks
            or self.actual_checks is self.verification.first_checks
            or self.actual_checks is self.verification.second_checks
            or self.actual_checks.core_checks
            is self.verification.first_checks.core_checks
            or self.actual_checks.core_checks
            is self.verification.second_checks.core_checks
            or self.actual_checks.core_checks.provisional_account_value
            is self.verification.first_checks.core_checks.provisional_account_value
            or self.actual_checks.core_checks.provisional_account_value
            is self.verification.second_checks.core_checks.provisional_account_value
        ):
            raise ValueError(
                "actual checked transition graph is aliased or differs from the "
                "verified expectation"
            )


FiPilotLocalAdmissionResult: TypeAlias = (
    FiPilotAdmittedTransitionMatched | FiPilotLocalAdmissionRejected
)


@dataclass(frozen=True, slots=True, init=False)
class FiPilotLocalNamespaceHeadSwapReceipt:
    """Inert receipt for one isolated process-local namespace-head swap."""

    admitted_attempt: FiPilotAdmittedTransitionMatched
    state_namespace_id: str
    before_checkpoint_id: str
    after_checkpoint_id: str
    before_generation: int
    after_generation: int
    post_parent_checkpoint_id: str
    before_state_root: str
    after_state_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    commits_state: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    proves_atomic_process_local_namespace_head_swap: ClassVar[bool] = True
    proves_atomic_commit: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False
    proves_finality: ClassVar[bool] = False
    proves_current_head_after_return: ClassVar[bool] = False
    proves_main_fold_authorized: ClassVar[bool] = False
    proves_timeline: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False
    proves_current_reliance: ClassVar[bool] = False
    emits_portable_commit_proof: ClassVar[bool] = False
    proves_cross_process_durability: ClassVar[bool] = False

    def __init__(
        self,
        *,
        admitted_attempt: FiPilotAdmittedTransitionMatched,
        state_namespace_id: str,
        before_checkpoint_id: str,
        after_checkpoint_id: str,
        before_generation: int,
        after_generation: int,
        post_parent_checkpoint_id: str,
        before_state_root: str,
        after_state_root: str,
        _seal: object,
    ) -> None:
        if _seal is not _COMMITTED_SEAL:
            raise TypeError(
                "isolated FI pilot namespace commit receipts are created only "
                "inside the owner-held combined operation"
            )
        object.__setattr__(self, "admitted_attempt", admitted_attempt)
        object.__setattr__(self, "state_namespace_id", state_namespace_id)
        object.__setattr__(self, "before_checkpoint_id", before_checkpoint_id)
        object.__setattr__(self, "after_checkpoint_id", after_checkpoint_id)
        object.__setattr__(self, "before_generation", before_generation)
        object.__setattr__(self, "after_generation", after_generation)
        object.__setattr__(
            self, "post_parent_checkpoint_id", post_parent_checkpoint_id
        )
        object.__setattr__(self, "before_state_root", before_state_root)
        object.__setattr__(self, "after_state_root", after_state_root)
        self.recompute_validation()

    @property
    def committed_write_receipts(
        self,
    ) -> tuple[WriteReceiptAccountRecord, ...]:
        """Return the real checked batch receipts; no parallel ledger exists."""

        batch = self.admitted_attempt.actual_result.batch_result
        if type(batch) is not FiPromotionApplyBatchClosed:
            raise ValueError("committed admission no longer owns a closed batch")
        return batch.write_receipts

    @property
    def committed_mutation_boundary_proofs(
        self,
    ) -> tuple[MutationBoundaryProofAccountRecord, ...]:
        """Return the real checked batch boundary proofs."""

        batch = self.admitted_attempt.actual_result.batch_result
        if type(batch) is not FiPromotionApplyBatchClosed:
            raise ValueError("committed admission no longer owns a closed batch")
        return batch.mutation_boundary_proofs

    @deduplicate_nested_validation
    def recompute_validation(self) -> None:
        if type(self.admitted_attempt) is not FiPilotAdmittedTransitionMatched:
            raise TypeError(
                "admitted_attempt must be exactly FiPilotAdmittedTransitionMatched"
            )
        self.admitted_attempt.recompute_validation()
        before = self.admitted_attempt.verification.transition_context.checkpoint
        candidate = self.admitted_attempt.actual_result.candidate_snapshot
        if type(candidate) is not ImmutableIRStateSnapshot:
            raise TypeError("committed attempt must retain one exact candidate snapshot")
        if (
            type(self.state_namespace_id) is not str
            or not self.state_namespace_id
            or self.state_namespace_id != self.state_namespace_id.strip()
            or self.state_namespace_id != nfc(self.state_namespace_id)
        ):
            raise ValueError("state_namespace_id must be non-empty canonical NFC text")
        if any(
            type(value) is not str
            for value in (
                self.before_checkpoint_id,
                self.after_checkpoint_id,
                self.post_parent_checkpoint_id,
                self.before_state_root,
                self.after_state_root,
            )
        ):
            raise TypeError(
                "isolated namespace commit coordinates must be exact strings"
            )
        if (
            self.state_namespace_id != before.state_namespace_id
            or self.before_checkpoint_id != before.checkpoint_id
            or type(self.before_generation) is not int
            or self.before_generation < 0
            or type(self.after_generation) is not int
            or self.after_generation < 0
            or self.before_generation != before.head_generation
            or self.before_state_root != before.before_state_snapshot_root
            or self.after_generation != self.before_generation + 1
            or self.post_parent_checkpoint_id != self.before_checkpoint_id
            or self.after_state_root != candidate.snapshot_root
        ):
            raise ValueError(
                "isolated namespace commit coordinates do not continue the "
                "verified exact head and candidate"
            )
        after = PinnedStateCheckpointV2(
            before_state=candidate,
            state_namespace_id=before.state_namespace_id,
            head_generation=before.head_generation + 1,
            parent_checkpoint_id=before.checkpoint_id,
            work_id=before.work_id,
            branch_id=before.branch_id,
            account_version_ref=before.account_version_ref,
            scope_query_ref=before.scope_query_ref,
            capture_boundary=StableCaptureBoundary(),
            as_of=before.as_of,
        )
        if (
            not is_content_hash(self.after_checkpoint_id)
            or self.after_checkpoint_id != after.checkpoint_id
            or self.after_state_root != after.before_state_snapshot_root
        ):
            raise ValueError(
                "isolated namespace post-head identity differs from the "
                "reconstructed continuation checkpoint"
            )
        batch = self.admitted_attempt.actual_result.batch_result
        if (
            type(batch) is not FiPromotionApplyBatchClosed
            or len(batch.ordered_occurrences) != 1
            or len(batch.write_receipts) != 1
            or len(batch.mutation_boundary_proofs) != 1
            or batch.batch_before.snapshot_root != self.before_state_root
            or batch.batch_after.snapshot_root != self.after_state_root
            or self.before_state_root == self.after_state_root
            or any(
                occurrence.migration_events
                for occurrence in batch.ordered_occurrences
            )
            or self.committed_write_receipts is not batch.write_receipts
            or self.committed_mutation_boundary_proofs
            is not batch.mutation_boundary_proofs
        ):
            raise ValueError(
                "isolated namespace commit is outside the one-write, "
                "changed-root, no-migration pilot scope or does not retain "
                "the checked batch receipts"
            )


# Temporary import/pickle compatibility for the pre-convergence Python name.
# This is the same runtime type, not a second receipt or compatibility compiler.
FiPilotLocalNamespaceTransitionCommitted = FiPilotLocalNamespaceHeadSwapReceipt


FiPilotLocalCommitResult: TypeAlias = (
    FiPilotLocalNamespaceHeadSwapReceipt
    | FiPilotLocalCommitRejected
    | FiPilotLocalAdmissionRejected
)


def _fi_pilot_legal_address_wire(address: LegalAddress) -> dict[str, object]:
    return {
        "path": address.path,
        "ordinals": address.ordinals,
        "root": address.root,
        "special": None if address.special is None else address.special.value,
    }


def _fi_pilot_migration_witness_wire(
    witness: FiMigrationWitnessRecord,
) -> dict[str, object]:
    return {
        "disposition": witness.disposition.value,
        "string_map_entries": witness.string_map_entries,
        "residual_type": witness.residual_type,
    }


def _fi_pilot_migration_event_wire(
    event: FiMigrationEventRecord,
) -> dict[str, object]:
    return {
        "event_id": event.event_id,
        "kind": event.kind,
        "from_address": _fi_pilot_legal_address_wire(event.from_address),
        "to_address": _fi_pilot_legal_address_wire(event.to_address),
        "effective": event.effective,
        "source_statute": event.source_statute,
        "witness": _fi_pilot_migration_witness_wire(event.witness),
    }


def _fi_pilot_failed_apply_record_wire(
    record: FiFailedApplyRecord,
) -> dict[str, object]:
    return {
        "amendment_id": record.amendment_id,
        "description": record.description,
        "reason": record.reason,
        "target_section": record.target_section,
        "target_unit_kind": record.target_unit_kind,
        "target_chapter": record.target_chapter,
        "target_part": record.target_part,
        "target_subsection": record.target_subsection,
        "target_item": record.target_item,
        "reason_code": record.reason_code,
        "target_statute_id": record.target_statute_id,
    }


def _fi_pilot_finding_wire(finding: Finding) -> dict[str, object]:
    return {
        "kind": finding.kind,
        "role": finding.role,
        "stage": finding.stage,
        "detail": dict(finding.detail),
        "source_statute": finding.source_statute,
        "blocking": finding.blocking,
    }


def _fi_pilot_lane_item_wire(item: object) -> dict[str, object]:
    if type(item) is FiFailedApplyRecord:
        return _fi_pilot_failed_apply_record_wire(item)
    if type(item) is SourcePathology:
        return dict(item.as_detail())
    if type(item) is ApplyMutationEvent:
        return _serialize_apply_mutation_event(item)
    if type(item) is Finding:
        return _fi_pilot_finding_wire(item)
    if type(item) is MutationAccountingResult:
        return _serialize_mutation_accounting_result(item)
    if type(item) is FiMigrationEventRecord:
        return _fi_pilot_migration_event_wire(item)
    raise TypeError(
        "FI pilot lane wire projection requires an exact supported typed carrier: "
        f"{type(item).__name__}"
    )


def _fi_pilot_typed_lane_root(
    domain: str,
    items: tuple[object, ...],
) -> str:
    projections: list[object] = []
    for item in items:
        if not is_dataclass(item) or isinstance(item, type):
            raise TypeError(
                f"{domain} entries must be exact typed dataclass carriers"
            )
        projections.append(_fi_pilot_lane_item_wire(item))
    return content_address(domain, projections)  # type: ignore[arg-type]


def _fi_pilot_main_fold_artifact_delta_root(
    local_commit: FiPilotLocalNamespaceHeadSwapReceipt,
) -> str:
    """Hash artifacts from a commit validated by the owning boundary."""

    admitted = local_commit.admitted_attempt
    artifacts = admitted.actual_result.artifacts
    batch = admitted.actual_result.batch_result
    if type(batch) is not FiPromotionApplyBatchClosed:
        raise TypeError("FI pilot publication requires one closed transition account")
    account = admitted.actual_checks.core_checks.provisional_account_value
    return canonical_json_hash(
        {
            "schema": "lawvm.fi.pilot.main_fold_artifact_delta.v0",
            "transition_account_root": account.transition_account_root,
            "execution_subject_root": batch.execution_subject_root,
            "operation_id": batch.ordered_occurrences[0].resolved_op.op_id,
            "closed_operation_commitment": (
                admitted.verification.agreement.reconstruction
                .closed_operation_commitment
            ),
            "lane_counts": {
                "legal_operations": len(artifacts.emitted_legal_operations),
                "failed_records": len(artifacts.aggregate_failed_records),
                "source_pathologies": len(artifacts.source_pathologies),
                "mutation_events": len(artifacts.mutation_events),
                "findings": len(artifacts.findings),
                "observed_touch_results": len(
                    artifacts.observed_touch_results
                ),
                "write_receipts": len(artifacts.write_receipts),
                "write_audits": len(artifacts.write_audits),
                "migration_events": len(artifacts.emitted_migration_records),
            },
            "legal_operation_lane_root": content_address(
                "fi_pilot_main_fold_legal_operations",
                [
                    fi_composite_operation_projection(operation).selected_hash
                    for operation in artifacts.emitted_legal_operations
                ],
            ),
            "failed_record_lane_root": _fi_pilot_typed_lane_root(
                "fi_pilot_main_fold_failed_records",
                artifacts.aggregate_failed_records,
            ),
            "source_pathology_lane_root": _fi_pilot_typed_lane_root(
                "fi_pilot_main_fold_source_pathologies",
                artifacts.source_pathologies,
            ),
            "mutation_event_lane_root": _fi_pilot_typed_lane_root(
                "fi_pilot_main_fold_mutation_events",
                artifacts.mutation_events,
            ),
            "finding_lane_root": _fi_pilot_typed_lane_root(
                "fi_pilot_main_fold_findings",
                artifacts.findings,
            ),
            "touch_result_lane_root": _fi_pilot_typed_lane_root(
                "fi_pilot_main_fold_touch_results",
                artifacts.observed_touch_results,
            ),
            "write_receipt_lane_root": content_address(
                "fi_pilot_main_fold_write_receipts",
                [
                    record.write_receipt_account_leaf_hash
                    for record in batch.write_receipts
                ],
            ),
            "write_audit_lane_root": content_address(
                "fi_pilot_main_fold_write_audits",
                [
                    record.observed_write_audit_account_leaf_hash
                    for record in batch.write_audits
                ],
            ),
            "migration_lane_root": _fi_pilot_typed_lane_root(
                "fi_pilot_main_fold_migrations",
                artifacts.emitted_migration_records,
            ),
            "write_receipt_leaf_hashes": [
                record.write_receipt_account_leaf_hash
                for record in batch.write_receipts
            ],
            "write_audit_leaf_hashes": [
                record.observed_write_audit_account_leaf_hash
                for record in batch.write_audits
            ],
            "mutation_boundary_proof_leaf_hashes": [
                record.mutation_boundary_proof_account_leaf_hash
                for record in batch.mutation_boundary_proofs
            ],
        }
    )


@dataclass(frozen=True, slots=True, init=False)
class FiPilotMainFoldPublicationPrepared:
    """Slot-scoped authority for one exact retained terminal before rebind."""

    local_commit: FiPilotLocalNamespaceHeadSwapReceipt
    amendment_id: str
    scheduled_op_id: str
    executor_before_state_root: str
    executor_after_state_root: str
    executor_before_revision: int
    executor_after_revision: int
    artifact_delta_root: str

    rule_id: ClassVar[str] = FI_PILOT_MAIN_FOLD_PUBLICATION_RULE_ID
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = True
    publishes_state: ClassVar[bool] = False
    authorizes_exact_terminal_publication: ClassVar[bool] = True
    proves_main_fold_authorized: ClassVar[bool] = True
    proves_atomic_commit: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False
    proves_finality: ClassVar[bool] = False

    def __init__(
        self,
        *,
        local_commit: FiPilotLocalNamespaceHeadSwapReceipt,
        amendment_id: str,
        scheduled_op_id: str,
        executor_before_state_root: str,
        executor_after_state_root: str,
        executor_before_revision: int,
        executor_after_revision: int,
        artifact_delta_root: str,
        _seal: object,
    ) -> None:
        if _seal is not _MAIN_FOLD_PREPARATION_SEAL:
            raise TypeError(
                "FI pilot publication authority is prepared only for the "
                "executor's exact live substitution slot"
            )
        object.__setattr__(self, "local_commit", local_commit)
        object.__setattr__(self, "amendment_id", amendment_id)
        object.__setattr__(self, "scheduled_op_id", scheduled_op_id)
        object.__setattr__(
            self, "executor_before_state_root", executor_before_state_root
        )
        object.__setattr__(
            self, "executor_after_state_root", executor_after_state_root
        )
        object.__setattr__(
            self, "executor_before_revision", executor_before_revision
        )
        object.__setattr__(
            self, "executor_after_revision", executor_after_revision
        )
        object.__setattr__(self, "artifact_delta_root", artifact_delta_root)
        self.recompute_validation()

    @deduplicate_nested_validation
    def recompute_validation(self) -> None:
        if type(self.local_commit) is not FiPilotLocalNamespaceHeadSwapReceipt:
            raise TypeError("local_commit has the wrong exact type")
        self.local_commit.recompute_validation()
        admitted = self.local_commit.admitted_attempt
        artifacts = admitted.actual_result.artifacts
        if len(artifacts.apply_results) != 1:
            raise ValueError("prepared publication requires one exact terminal")
        terminal = artifacts.apply_results[0]
        prefix_revision = (
            admitted.verification.agreement.upstream_join.capture.prefix_revision
        )
        if (
            self.amendment_id != admitted.actual_result.environment.amendment_id
            or self.scheduled_op_id != terminal.audit.op_id
            or self.executor_before_state_root != self.local_commit.before_state_root
            or self.executor_after_state_root != self.local_commit.after_state_root
            or self.executor_before_revision != prefix_revision
            or self.executor_after_revision != terminal.state.revision
            or self.executor_after_revision != self.executor_before_revision + 1
            or self.artifact_delta_root
            != _fi_pilot_main_fold_artifact_delta_root(self.local_commit)
        ):
            raise ValueError(
                "prepared FI pilot publication differs from its exact live "
                "slot, captured prefix, or retained terminal"
            )


@validation_traversal_boundary
def prepare_fi_pilot_main_fold_publication(
    *,
    local_commit: FiPilotLocalNamespaceHeadSwapReceipt,
    amendment_id: str,
    scheduled_op_id: str,
    executor_before_state_root: str,
    executor_before_revision: int,
) -> FiPilotMainFoldPublicationPrepared:
    """Authorize only the exact already-validated terminal for this live slot."""

    local_commit.recompute_validation()
    terminal = local_commit.admitted_attempt.actual_result.artifacts.apply_results[0]
    return FiPilotMainFoldPublicationPrepared(
        local_commit=local_commit,
        amendment_id=amendment_id,
        scheduled_op_id=scheduled_op_id,
        executor_before_state_root=executor_before_state_root,
        executor_after_state_root=local_commit.after_state_root,
        executor_before_revision=executor_before_revision,
        executor_after_revision=terminal.state.revision,
        artifact_delta_root=_fi_pilot_main_fold_artifact_delta_root(
            local_commit
        ),
        _seal=_MAIN_FOLD_PREPARATION_SEAL,
    )


@dataclass(frozen=True, slots=True, init=False)
class FiPilotMainFoldPublicationReceipt:
    """Sealed postcondition for the admitted terminal published by the FI fold."""

    publication_authorization: FiPilotMainFoldPublicationPrepared
    local_commit: FiPilotLocalNamespaceHeadSwapReceipt
    amendment_id: str
    execution_subject_root: str
    scheduled_op_id: str
    closed_operation_commitment: str
    owner_before_checkpoint_id: str
    owner_after_checkpoint_id: str
    executor_before_state_root: str
    executor_after_state_root: str
    executor_before_revision: int
    executor_after_revision: int
    terminal_disposition: str
    transition_account_root: str
    write_receipt_leaf_hashes: tuple[str, ...]
    write_audit_leaf_hashes: tuple[str, ...]
    mutation_boundary_proof_leaf_hashes: tuple[str, ...]
    artifact_delta_root: str

    rule_id: ClassVar[str] = FI_PILOT_MAIN_FOLD_PUBLICATION_RULE_ID
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = True
    publishes_state: ClassVar[bool] = True
    proves_main_fold_authorized: ClassVar[bool] = True
    proves_exact_terminal_substitution: ClassVar[bool] = True
    commits_state: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False
    proves_finality: ClassVar[bool] = False
    proves_timeline: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False
    proves_current_owner_head: ClassVar[bool] = False

    def __init__(
        self,
        *,
        publication_authorization: FiPilotMainFoldPublicationPrepared,
        amendment_id: str,
        executor_before_state_root: str,
        executor_after_state_root: str,
        executor_before_revision: int,
        executor_after_revision: int,
        terminal_disposition: str,
        artifact_delta_root: str,
        _seal: object,
    ) -> None:
        if _seal is not _MAIN_FOLD_PUBLICATION_SEAL:
            raise TypeError(
                "FI pilot publication receipts are created only at the "
                "executor's successful return boundary"
            )
        publication_authorization.recompute_validation()
        local_commit = publication_authorization.local_commit
        admitted = local_commit.admitted_attempt
        batch = admitted.actual_result.batch_result
        if type(batch) is not FiPromotionApplyBatchClosed:
            raise TypeError("published FI pilot transition must retain a closed batch")
        occurrence = batch.ordered_occurrences[0]
        account = admitted.actual_checks.core_checks.provisional_account_value
        object.__setattr__(
            self,
            "publication_authorization",
            publication_authorization,
        )
        object.__setattr__(self, "local_commit", local_commit)
        object.__setattr__(self, "amendment_id", amendment_id)
        object.__setattr__(
            self, "execution_subject_root", batch.execution_subject_root
        )
        object.__setattr__(
            self, "scheduled_op_id", occurrence.resolved_op.op_id
        )
        object.__setattr__(
            self,
            "closed_operation_commitment",
            admitted.verification.agreement.reconstruction.closed_operation_commitment,
        )
        object.__setattr__(
            self,
            "owner_before_checkpoint_id",
            local_commit.before_checkpoint_id,
        )
        object.__setattr__(
            self,
            "owner_after_checkpoint_id",
            local_commit.after_checkpoint_id,
        )
        object.__setattr__(
            self, "executor_before_state_root", executor_before_state_root
        )
        object.__setattr__(
            self, "executor_after_state_root", executor_after_state_root
        )
        object.__setattr__(
            self, "executor_before_revision", executor_before_revision
        )
        object.__setattr__(
            self, "executor_after_revision", executor_after_revision
        )
        object.__setattr__(self, "terminal_disposition", terminal_disposition)
        object.__setattr__(
            self, "transition_account_root", account.transition_account_root
        )
        object.__setattr__(
            self,
            "write_receipt_leaf_hashes",
            tuple(
                record.write_receipt_account_leaf_hash
                for record in batch.write_receipts
            ),
        )
        object.__setattr__(
            self,
            "write_audit_leaf_hashes",
            tuple(
                record.observed_write_audit_account_leaf_hash
                for record in batch.write_audits
            ),
        )
        object.__setattr__(
            self,
            "mutation_boundary_proof_leaf_hashes",
            tuple(
                record.mutation_boundary_proof_account_leaf_hash
                for record in batch.mutation_boundary_proofs
            ),
        )
        object.__setattr__(self, "artifact_delta_root", artifact_delta_root)
        self.recompute_validation()

    @deduplicate_nested_validation
    def recompute_validation(self) -> None:
        if type(self.publication_authorization) is not FiPilotMainFoldPublicationPrepared:
            raise TypeError("publication_authorization has the wrong exact type")
        self.publication_authorization.recompute_validation()
        if type(self.local_commit) is not FiPilotLocalNamespaceHeadSwapReceipt:
            raise TypeError("local_commit has the wrong exact type")
        self.local_commit.recompute_validation()
        admitted = self.local_commit.admitted_attempt
        batch = admitted.actual_result.batch_result
        if (
            type(batch) is not FiPromotionApplyBatchClosed
            or len(batch.ordered_occurrences) != 1
        ):
            raise ValueError("publication requires one exact closed batch occurrence")
        occurrence = batch.ordered_occurrences[0]
        account = admitted.actual_checks.core_checks.provisional_account_value
        artifacts = admitted.actual_result.artifacts
        apply_result = artifacts.apply_results[0]
        if (
            self.local_commit is not self.publication_authorization.local_commit
            or self.executor_before_state_root
            != self.publication_authorization.executor_before_state_root
            or self.executor_after_state_root
            != self.publication_authorization.executor_after_state_root
            or self.executor_before_revision
            != self.publication_authorization.executor_before_revision
            or self.executor_after_revision
            != self.publication_authorization.executor_after_revision
            or self.artifact_delta_root
            != self.publication_authorization.artifact_delta_root
            or
            self.amendment_id != admitted.actual_result.environment.amendment_id
            or self.execution_subject_root != batch.execution_subject_root
            or self.scheduled_op_id != occurrence.resolved_op.op_id
            or self.closed_operation_commitment
            != admitted.verification.agreement.reconstruction.closed_operation_commitment
            or self.owner_before_checkpoint_id
            != self.local_commit.before_checkpoint_id
            or self.owner_after_checkpoint_id
            != self.local_commit.after_checkpoint_id
            or self.executor_before_state_root != self.local_commit.before_state_root
            or self.executor_after_state_root != self.local_commit.after_state_root
            or self.executor_after_revision != self.executor_before_revision + 1
            or self.executor_after_revision != apply_result.state.revision
            or self.terminal_disposition != str(apply_result.disposition)
            or self.transition_account_root != account.transition_account_root
            or account.recompute_root() != account.transition_account_root
            or self.write_receipt_leaf_hashes
            != tuple(record.recompute_leaf_hash() for record in batch.write_receipts)
            or self.write_audit_leaf_hashes
            != tuple(record.recompute_leaf_hash() for record in batch.write_audits)
            or self.mutation_boundary_proof_leaf_hashes
            != tuple(
                record.recompute_leaf_hash()
                for record in batch.mutation_boundary_proofs
            )
            or self.artifact_delta_root
            != _fi_pilot_main_fold_artifact_delta_root(self.local_commit)
        ):
            raise ValueError(
                "FI pilot publication differs from its live admission, "
                "transition account, or executor coordinates"
            )
        for field_name, value in (
            ("execution_subject_root", self.execution_subject_root),
            ("closed_operation_commitment", self.closed_operation_commitment),
            ("owner_before_checkpoint_id", self.owner_before_checkpoint_id),
            ("owner_after_checkpoint_id", self.owner_after_checkpoint_id),
            ("executor_before_state_root", self.executor_before_state_root),
            ("executor_after_state_root", self.executor_after_state_root),
            ("transition_account_root", self.transition_account_root),
            ("artifact_delta_root", self.artifact_delta_root),
        ):
            if not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        if (
            type(self.executor_before_revision) is not int
            or self.executor_before_revision < 0
            or type(self.executor_after_revision) is not int
            or type(self.terminal_disposition) is not str
            or not self.terminal_disposition
            or self.terminal_disposition != nfc(self.terminal_disposition)
        ):
            raise ValueError("executor revisions or terminal disposition are invalid")


@validation_traversal_boundary
def build_fi_pilot_main_fold_publication_receipt(
    *,
    publication_authorization: FiPilotMainFoldPublicationPrepared,
    amendment_id: str,
    executor_before_state_root: str,
    executor_after_state_root: str,
    executor_before_revision: int,
    executor_after_revision: int,
    terminal_disposition: str,
    emitted_legal_operations: tuple[LegalOperation, ...],
    source_pathologies: tuple[SourcePathology, ...],
    mutation_events: tuple[ApplyMutationEvent, ...],
    findings: tuple[Finding, ...],
    observed_touch_results: tuple[MutationAccountingResult, ...],
    write_receipts: tuple[WriteReceipt, ...],
    write_audits: tuple[ObservedWriteAudit, ...],
) -> FiPilotMainFoldPublicationReceipt:
    """Validate exact per-op sink slices and seal their checked account root."""

    publication_authorization.recompute_validation()
    local_commit = publication_authorization.local_commit
    artifacts = local_commit.admitted_attempt.actual_result.artifacts
    if (
        emitted_legal_operations != artifacts.emitted_legal_operations
        or source_pathologies != artifacts.source_pathologies
        or mutation_events != artifacts.mutation_events
        or findings != artifacts.findings
        or observed_touch_results != artifacts.observed_touch_results
        or write_receipts != artifacts.write_receipts
        or write_audits != artifacts.write_audits
    ):
        raise ValueError(
            "FI pilot executor artifact slices differ from the admitted terminal"
        )
    if (
        artifacts.aggregate_failed_records
        or artifacts.emitted_migration_records
        or artifacts.terminal_residuals
        or artifacts.projection_residuals
        or local_commit.admitted_attempt.actual_result.execution_failures
    ):
        raise ValueError("FI pilot publication cannot hide unsupported residual lanes")
    batch = local_commit.admitted_attempt.actual_result.batch_result
    if type(batch) is not FiPromotionApplyBatchClosed:
        raise TypeError("FI pilot publication requires one closed transition account")
    return FiPilotMainFoldPublicationReceipt(
        publication_authorization=publication_authorization,
        amendment_id=amendment_id,
        executor_before_state_root=executor_before_state_root,
        executor_after_state_root=executor_after_state_root,
        executor_before_revision=executor_before_revision,
        executor_after_revision=executor_after_revision,
        terminal_disposition=terminal_disposition,
        artifact_delta_root=_fi_pilot_main_fold_artifact_delta_root(
            local_commit
        ),
        _seal=_MAIN_FOLD_PUBLICATION_SEAL,
    )


@dataclass(frozen=True, slots=True)
class _FiPilotLocalNamespaceHead:
    """One immutable owner head; replacing its reference is the S7 CAS point."""

    snapshot: ImmutableIRStateSnapshot
    checkpoint: PinnedStateCheckpointV2

    def __post_init__(self) -> None:
        self.recompute_validation()

    def recompute_validation(self) -> None:
        """Revalidate the live frozen carrier; object.__setattr__ can forge it."""

        if type(self.snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("head snapshot must be exactly ImmutableIRStateSnapshot")
        if type(self.checkpoint) is not PinnedStateCheckpointV2:
            raise TypeError("head checkpoint must be exactly PinnedStateCheckpointV2")
        if (
            self.snapshot.recompute_root() != self.snapshot.snapshot_root
            or self.checkpoint.recompute_id() != self.checkpoint.checkpoint_id
            or self.snapshot.snapshot_root
            != self.checkpoint.before_state_snapshot_root
            or self.snapshot.node_count != self.checkpoint.node_count
        ):
            raise ValueError("head snapshot and checkpoint are stale or divergent")


def _build_local_namespace_head(
    *,
    snapshot: ImmutableIRStateSnapshot,
    state_namespace_id: str,
    head_generation: int,
    parent_checkpoint_id: str,
    work_id: str,
    branch_id: str,
    account_version_ref: ArtifactRef,
    scope_query_ref: ArtifactRef,
    as_of: str,
) -> _FiPilotLocalNamespaceHead:
    """Detach and validate a complete head before it can be installed."""

    if type(snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("snapshot must be exactly ImmutableIRStateSnapshot")
    detached = ImmutableIRStateSnapshot(
        exclusively_owned_root=snapshot.to_ir_node()
    )
    checkpoint = PinnedStateCheckpointV2(
        before_state=detached,
        state_namespace_id=state_namespace_id,
        head_generation=head_generation,
        parent_checkpoint_id=parent_checkpoint_id,
        work_id=work_id,
        branch_id=branch_id,
        account_version_ref=account_version_ref,
        scope_query_ref=scope_query_ref,
        capture_boundary=StableCaptureBoundary(),
        as_of=as_of,
    )
    return _FiPilotLocalNamespaceHead(
        snapshot=detached,
        checkpoint=checkpoint,
    )


class FiPilotLocalNamespaceHeadOwner:
    """Single-process owner of one detached, non-published FI pilot head."""

    __slots__ = ("_active_reservation", "_head", "_lock")

    def __init__(
        self,
        *,
        before_state: ImmutableIRStateSnapshot,
        state_namespace_id: str,
        head_generation: int,
        parent_checkpoint_id: str,
        work_id: str,
        branch_id: str,
        account_version_ref: ArtifactRef,
        scope_query_ref: ArtifactRef,
        as_of: str,
    ) -> None:
        self._head = _build_local_namespace_head(
            snapshot=before_state,
            state_namespace_id=state_namespace_id,
            head_generation=head_generation,
            parent_checkpoint_id=parent_checkpoint_id,
            work_id=work_id,
            branch_id=branch_id,
            account_version_ref=account_version_ref,
            scope_query_ref=scope_query_ref,
            as_of=as_of,
        )
        self._lock = RLock()
        self._active_reservation: object | None = None

    def _checkpoint_unlocked(self) -> PinnedStateCheckpointV2:
        return self._head.checkpoint

    @property
    def current_checkpoint_id(self) -> str:
        with self._lock:
            return self._checkpoint_unlocked().checkpoint_id

    @property
    def current_state_root(self) -> str:
        with self._lock:
            return self._head.snapshot.recompute_root()

    def _matches_unlocked(self, expected: PinnedStateCheckpointV2) -> bool:
        try:
            self._head.recompute_validation()
        except (AttributeError, TypeError, ValueError):
            return False
        return (
            compare_pinned_state_checkpoints_exactly(
                self._head.checkpoint,
                expected,
            )
            is PinnedStateCheckpointMatchStatus.MATCHED
        )


def _rejected(
    code: FiPilotLocalAdmissionRejectionCode,
    diagnostic: str,
    *,
    checkpoint_id: str = "",
) -> FiPilotLocalAdmissionRejected:
    return FiPilotLocalAdmissionRejected(
        code=code,
        diagnostic=nfc(diagnostic.strip())[:400],
        head_checkpoint_id=checkpoint_id,
    )


def _validated_admission_promotion_dossier(
    verification: FiPilotDryRunTransitionVerified,
) -> PromotionDossier | FiPilotLocalAdmissionRejected:
    """Recompute the exact non-portable proof chain for local admission.

    The returned dossier is evidence, never a serialized capability.  This
    phase-local predicate accepts only the freshly reconstructed FI proof graph
    and does not consult the legacy permit minter.
    """

    if type(verification) is not FiPilotDryRunTransitionVerified:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED,
            "promotion dossier composition requires one exact verified transition",
        )
    try:
        verification.recompute_validation()
        projected = project_fi_pilot_promotion_dossier(verification)
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED,
            (
                "promotion dossier composition failed: "
                f"{str(error) or type(error).__name__}"
            ),
        )
    if type(projected) is not PromotionDossier:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED,
            "promotion dossier projection remained blocked",
        )
    try:
        first_link = validate_first_link_bindings(projected)
        source_witness_set = projected.source_witness_set
        candidate_set = projected.candidate_set
        proof = projected.dry_run_transition_proof
        decision = projected.adjudication_decision
        live_root = projected.recompute_root()
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED,
            (
                "promotion dossier validation failed: "
                f"{str(error) or type(error).__name__}"
            ),
        )
    if source_witness_set is None or candidate_set is None:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED,
            "promotion dossier omits its source or candidate-set carrier",
        )
    residual_ids = tuple(
        residual.residual_id for residual in projected.residuals
    )
    disposition_ids = tuple(
        disposition.disposition_id
        for disposition in projected.residual_dispositions
    )
    claim = verification.agreement.upstream_join.member.candidate_claim
    assessment = verification.agreement.authorization_assessment
    account_validation = verification.transition_account_validation
    account = account_validation.account
    reconstruction = verification.transition_account_reconstruction
    context = verification.transition_context
    selection = verification.selection
    checkpoint = context.checkpoint
    expected_dispositions = tuple(
        sorted(
            _fi_pilot_residual_dispositions(
                verification.agreement.upstream_join
            ),
            key=lambda item: item.original_residual_id,
        )
    )
    if (
        not first_link.valid
        or projected.missing_carriers()
        or projected.grants_execution_permit is not False
        or projected.authorizes_mutation is not False
        or live_root != projected.promotion_dossier_root
        or projected.source_witness_set_id
        != source_witness_set.recompute_id()
        or projected.candidate_set_id
        != candidate_set.recompute_hash()
        or projected.candidate_claim_id != claim.recompute_id()
        or projected.assessment_id != assessment.recompute_id()
        or proof is None
        or projected.dry_run_proof_id != proof.recompute_id()
        or proof.dry_run_proof_id != proof.recompute_id()
        or proof.candidate_claim_id != claim.recompute_id()
        or proof.assessment_id != assessment.recompute_id()
        or proof.policy_id != assessment.policy_id
        or proof.profile_id != assessment.profile_id
        or proof.policy_profile_fingerprint
        != assessment.policy_profile_fingerprint
        or proof.phase_status is not DryRunStatus.PROVED
        or proof.mutation_boundary_status is not ProofCheckStatus.CLEAN
        or proof.occupancy_status is not ProofCheckStatus.CLEAN
        or proof.conservation_status is not ProofCheckStatus.CLEAN
        or proof.transition_account_validation_status
        is not ProofCheckStatus.CLEAN
        or proof.reconstruction_status is not ProofCheckStatus.CLEAN
        or not all(
            (
                proof.transition_account_root,
                proof.transition_account_validation_root,
                proof.transition_account_validation_profile_id,
                proof.primitive_manifest_hash,
                proof.reconstruction_verification_root,
                proof.reconstruction_profile_id,
                proof.transition_context_root,
                proof.transition_selection_id,
                proof.checkpoint_id,
                proof.target_selection_proof_root,
                proof.temporal_selection_proof_root,
            )
        )
        or account is None
        or proof.transition_account_root != account.recompute_root()
        or proof.transition_account_validation_root
        != account_validation.recompute_validation_result_root()
        or proof.transition_account_validation_profile_id
        != account_validation.validation_profile_id
        or proof.primitive_manifest_hash != reconstruction.primitive_manifest_hash
        or proof.reconstruction_verification_root
        != reconstruction.recompute_reconstruction_verification_root()
        or proof.reconstruction_profile_id
        != reconstruction.reconstruction_profile_id
        or proof.transition_context_root != context.recompute_root()
        or proof.transition_selection_id != selection.recompute_id()
        or proof.checkpoint_id != checkpoint.recompute_id()
        or proof.target_selection_proof_root
        != verification.agreement.upstream_join.recompute_candidate_resolution_proof_root()
        or proof.temporal_selection_proof_root
        != _fi_pilot_temporal_selection_proof_root(verification)
        or decision is None
        or projected.adjudication_decision_id != decision.recompute_id()
        or decision.adjudication_decision_id != decision.recompute_id()
        or decision.candidate_claim_id != claim.recompute_id()
        or decision.dry_run_proof_id != proof.recompute_id()
        or decision.policy_id != assessment.policy_id
        or decision.authority_regime != claim.authority_regime
        or decision.resolution_status
        is not AdjudicationStatus.SOURCE_PROOF_SUFFICIENT
        or decision.dependency_heads != projected.dependencies
        or projected.dependencies != context.dependency_heads
        or decision.revocation_heads != projected.revocation_heads
        or projected.revocation_heads != context.revocation_heads
        or set(decision.residual_disposition_ids) != set(disposition_ids)
        or not projected.residuals
        or not all(residual.is_open_blocking for residual in projected.residuals)
        or len(projected.residual_dispositions) != len(projected.residuals)
        or projected.residual_dispositions != expected_dispositions
        or {
            disposition.original_residual_id
            for disposition in projected.residual_dispositions
        }
        != set(residual_ids)
        or any(
            disposition.disposition_status
            is not ResidualDispositionStatus.RESOLVED
            for disposition in projected.residual_dispositions
        )
    ):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.PROMOTION_DOSSIER_REJECTED,
            "promotion dossier lacks one exact live account, selection, "
            "reconstruction, head, or residual-disposition proof",
        )
    return projected


def _live_checkpoint_id_or_empty(
    owner: FiPilotLocalNamespaceHeadOwner,
) -> str:
    """Return only a revalidated live diagnostic coordinate."""

    if type(owner) is not FiPilotLocalNamespaceHeadOwner:
        return ""
    head = owner._head
    if type(head) is not _FiPilotLocalNamespaceHead:
        return ""
    try:
        head.recompute_validation()
    except (AttributeError, TypeError, ValueError):
        return ""
    checkpoint_id = head.checkpoint.checkpoint_id
    return checkpoint_id if is_content_hash(checkpoint_id) else ""


def _invoke_admitted_fi_pilot_attempt(
    request: FiPromotionShadowRequest,
    _registered_runner=run_fi_promotion_shadow_batch,
) -> FiPromotionShadowResult:
    """Invoke the captured FI shadow executor; callers cannot supply a callback."""

    return _registered_runner(request)


def _run_admitted_attempt_unlocked(
    *,
    owner: FiPilotLocalNamespaceHeadOwner,
    head_before: _FiPilotLocalNamespaceHead,
    verification: FiPilotDryRunTransitionVerified,
    context: StatuteContext,
    strict_profile: StrictProfile | None,
) -> FiPilotLocalAdmissionResult:
    """Run the checked third attempt while the exact owner head is reserved."""

    if owner._active_reservation is None:
        raise RuntimeError(
            "FI_PILOT_ADMISSION_RESERVATION_ABSENT: checked attempt requires "
            "one active owner-held reservation"
        )
    promotion_dossier = _validated_admission_promotion_dossier(verification)
    if type(promotion_dossier) is FiPilotLocalAdmissionRejected:
        return promotion_dossier
    assert type(promotion_dossier) is PromotionDossier
    if owner._head is not head_before:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
            "FI pilot namespace head changed before the checked attempt",
            checkpoint_id=_live_checkpoint_id_or_empty(owner),
        )
    try:
        head_before.recompute_validation()
    except (AttributeError, TypeError, ValueError):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
            "FI pilot namespace head is stale or internally divergent",
            checkpoint_id=(
                verification.transition_context.checkpoint.checkpoint_id
            ),
        )
    checkpoint_before = head_before.checkpoint
    checkpoint_before_id = checkpoint_before.checkpoint_id
    checkpoint_before_generation = checkpoint_before.head_generation
    checkpoint_before_parent_id = checkpoint_before.parent_checkpoint_id
    expected_environment = verification.agreement.first_result.environment
    try:
        supplied_base_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=context.base_ir
        )
        supplied_base_xml_sha256 = hashlib.sha256(
            context.base_xml_bytes
        ).hexdigest()
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.INPUT_INVALID,
            (
                "supplied FI execution environment is invalid: "
                f"{str(error) or type(error).__name__}"
            ),
            checkpoint_id=checkpoint_before_id,
        )
    if (
        context.id != expected_environment.statute_id
        or context.title != expected_environment.context_title
        or supplied_base_snapshot != expected_environment.context_base_snapshot
        or supplied_base_xml_sha256
        != expected_environment.context_base_xml_sha256
        or strict_profile != expected_environment.strict_profile
    ):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.INPUT_INVALID,
            (
                "supplied FI context or strict profile differs from the "
                "verified execution environment"
            ),
            checkpoint_id=checkpoint_before_id,
        )
    request = _build_fi_pilot_shadow_request(
        observed_input=verification.observed_input,
        join=verification.agreement.upstream_join,
        starting_snapshot=head_before.snapshot,
        context=context,
        amendment_id=verification.agreement.first_result.environment.amendment_id,
        replay_mode=verification.agreement.first_result.environment.replay_mode,
        strict_profile=strict_profile,
        expected_preapply_occupancy=(
            verification.agreement.expected_preapply_occupancy
        ),
    )
    actual = _invoke_admitted_fi_pilot_attempt(request)
    if (
        type(actual) is not FiPromotionShadowExecuted
        or actual.disposition
        is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
        or type(actual.batch_result) is not FiPromotionApplyBatchClosed
    ):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.EXECUTION_NOT_COMPLETE,
            "admitted FI pilot attempt did not produce a complete candidate",
            checkpoint_id=checkpoint_before_id,
        )
    try:
        validate_fi_promotion_shadow_candidate(actual)
    except (TypeError, ValueError) as error:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.EXECUTION_NOT_COMPLETE,
            (
                "admitted FI pilot candidate reconciliation failed: "
                f"{str(error) or type(error).__name__}"
            ),
            checkpoint_id=checkpoint_before_id,
        )
    inputs = _fi_pilot_transition_inputs(verification.agreement.upstream_join)
    actual_checks = finalize_fi_promotion_transition_preflight(
        execution_subject=inputs.execution_subject,
        transition_context=verification.transition_context,
        selection=verification.selection,
        occurrence_population=inputs.occurrence_population,
        resolver_evidence=inputs.resolver_evidence,
        closed_batch=actual.batch_result,
    )
    if type(actual_checks) is TransitionAccountPreflightResult:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.ACCOUNT_CHECK_REJECTED,
            "admitted FI pilot attempt failed transition preflight",
            checkpoint_id=checkpoint_before_id,
        )
    assert type(actual_checks) is FiTransitionAccountPreflightChecked
    if (
        actual_checks != verification.first_checks
        or actual_checks != verification.second_checks
    ):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.EXPECTED_ACTUAL_MISMATCH,
            "actual checked transition content differs from both verified lanes",
            checkpoint_id=checkpoint_before_id,
        )
    try:
        head_before.recompute_validation()
    except (AttributeError, TypeError, ValueError):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
            "FI pilot namespace head became stale during the checked attempt",
            checkpoint_id=(
                verification.transition_context.checkpoint.checkpoint_id
            ),
        )
    if (
        owner._head is not head_before
        or not owner._matches_unlocked(
            verification.transition_context.checkpoint
        )
    ):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
            "FI pilot namespace head changed during the checked attempt",
            checkpoint_id=_live_checkpoint_id_or_empty(owner),
        )
    return FiPilotAdmittedTransitionMatched(
        verification=verification,
        promotion_dossier=promotion_dossier,
        head_before_checkpoint_id=checkpoint_before_id,
        head_after_checkpoint_id=checkpoint_before_id,
        head_generation=checkpoint_before_generation,
        parent_checkpoint_id=checkpoint_before_parent_id,
        actual_result=actual,
        actual_checks=actual_checks,
        _seal=_MATCHED_SEAL,
    )


def try_admit_fi_pilot_transition(
    *,
    owner: FiPilotLocalNamespaceHeadOwner | None,
    verification: FiPilotDryRunTransitionVerified,
    context: StatuteContext,
    strict_profile: StrictProfile | None,
) -> FiPilotLocalAdmissionResult:
    """Admit and check one isolated attempt while owning the exact live head."""

    if type(owner) is not FiPilotLocalNamespaceHeadOwner:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.INPUT_INVALID,
            "owner must be exactly FiPilotLocalNamespaceHeadOwner",
        )
    if type(verification) is not FiPilotDryRunTransitionVerified:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED,
            "admission requires one exact verified FI transition",
        )
    if type(context) is not StatuteContext:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.INPUT_INVALID,
            "context must be exactly StatuteContext",
        )
    if not owner._lock.acquire(blocking=False):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.HEAD_BUSY,
            "FI pilot namespace head is reserved by a competing attempt",
        )
    try:
        if owner._active_reservation is not None:
            return _rejected(
                FiPilotLocalAdmissionRejectionCode.HEAD_BUSY,
                "FI pilot namespace head already has an active reservation",
                checkpoint_id=_live_checkpoint_id_or_empty(owner),
            )
        verification.recompute_validation()
        expected = verification.transition_context.checkpoint
        head_before = owner._head
        if not owner._matches_unlocked(expected):
            return _rejected(
                FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
                "live FI pilot namespace head differs from the verified checkpoint",
                checkpoint_id=_live_checkpoint_id_or_empty(owner),
            )
        reservation = object()
        owner._active_reservation = reservation
        try:
            return _run_admitted_attempt_unlocked(
                owner=owner,
                head_before=head_before,
                verification=verification,
                context=context,
                strict_profile=strict_profile,
            )
        finally:
            if owner._active_reservation is not reservation:
                raise RuntimeError(
                    "FI_PILOT_ADMISSION_RESERVATION_LOST: active reservation "
                    "changed inside the exact-head critical section"
                )
            owner._active_reservation = None
    finally:
        owner._lock.release()


@dataclass(frozen=True, slots=True)
class _FiPilotPreparedLocalCommit:
    """Fully validated values prepared before the one owner-head assignment."""

    next_head: _FiPilotLocalNamespaceHead
    receipt: FiPilotLocalNamespaceHeadSwapReceipt

    def __post_init__(self) -> None:
        if type(self.next_head) is not _FiPilotLocalNamespaceHead:
            raise TypeError("next_head must be the exact private FI head carrier")
        if type(self.receipt) is not FiPilotLocalNamespaceHeadSwapReceipt:
            raise TypeError("receipt must be the exact isolated commit terminal")
        self.receipt.recompute_validation()
        if (
            self.next_head.checkpoint.checkpoint_id
            != self.receipt.after_checkpoint_id
            or self.next_head.snapshot.snapshot_root
            != self.receipt.after_state_root
        ):
            raise ValueError("prepared isolated head and receipt are divergent")


def _prepare_fi_pilot_local_commit(
    *,
    head_before: _FiPilotLocalNamespaceHead,
    admitted_attempt: FiPilotAdmittedTransitionMatched,
) -> _FiPilotPreparedLocalCommit:
    """Prepare the complete post-head and terminal before the CAS point."""

    if type(head_before) is not _FiPilotLocalNamespaceHead:
        raise TypeError("head_before must be the exact private FI head carrier")
    if type(admitted_attempt) is not FiPilotAdmittedTransitionMatched:
        raise TypeError(
            "admitted_attempt must be exactly FiPilotAdmittedTransitionMatched"
        )
    admitted_attempt.recompute_validation()
    before = head_before.checkpoint
    if (
        admitted_attempt.head_before_checkpoint_id != before.checkpoint_id
        or admitted_attempt.head_after_checkpoint_id != before.checkpoint_id
    ):
        raise ValueError("admitted attempt does not bind the exact owner pre-head")
    candidate = admitted_attempt.actual_result.candidate_snapshot
    if type(candidate) is not ImmutableIRStateSnapshot:
        raise TypeError("admitted attempt has no exact candidate snapshot")
    next_head = _build_local_namespace_head(
        snapshot=candidate,
        state_namespace_id=before.state_namespace_id,
        head_generation=before.head_generation + 1,
        parent_checkpoint_id=before.checkpoint_id,
        work_id=before.work_id,
        branch_id=before.branch_id,
        account_version_ref=before.account_version_ref,
        scope_query_ref=before.scope_query_ref,
        as_of=before.as_of,
    )
    after = next_head.checkpoint
    receipt = FiPilotLocalNamespaceHeadSwapReceipt(
        admitted_attempt=admitted_attempt,
        state_namespace_id=before.state_namespace_id,
        before_checkpoint_id=before.checkpoint_id,
        after_checkpoint_id=after.checkpoint_id,
        before_generation=before.head_generation,
        after_generation=after.head_generation,
        post_parent_checkpoint_id=after.parent_checkpoint_id,
        before_state_root=before.before_state_snapshot_root,
        after_state_root=after.before_state_snapshot_root,
        _seal=_COMMITTED_SEAL,
    )
    return _FiPilotPreparedLocalCommit(
        next_head=next_head,
        receipt=receipt,
    )


def try_admit_and_commit_fi_pilot_transition(
    *,
    owner: FiPilotLocalNamespaceHeadOwner | None,
    verification: FiPilotDryRunTransitionVerified,
    context: StatuteContext,
    strict_profile: StrictProfile | None,
) -> FiPilotLocalCommitResult:
    """Check once, then swap one isolated namespace head under the same lock."""

    if type(owner) is not FiPilotLocalNamespaceHeadOwner:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.INPUT_INVALID,
            "owner must be exactly FiPilotLocalNamespaceHeadOwner",
        )
    if type(verification) is not FiPilotDryRunTransitionVerified:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED,
            "isolated commit requires one exact verified FI transition",
        )
    if type(context) is not StatuteContext:
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.INPUT_INVALID,
            "context must be exactly StatuteContext",
        )
    if not owner._lock.acquire(blocking=False):
        return _rejected(
            FiPilotLocalAdmissionRejectionCode.HEAD_BUSY,
            "FI pilot namespace head is reserved by a competing attempt",
        )
    try:
        if owner._active_reservation is not None:
            return _rejected(
                FiPilotLocalAdmissionRejectionCode.HEAD_BUSY,
                "FI pilot namespace head already has an active reservation",
                checkpoint_id=_live_checkpoint_id_or_empty(owner),
            )
        verification.recompute_validation()
        expected = verification.transition_context.checkpoint
        head_before = owner._head
        if not owner._matches_unlocked(expected):
            return _rejected(
                FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
                "live FI pilot namespace head differs from the verified checkpoint",
                checkpoint_id=_live_checkpoint_id_or_empty(owner),
            )
        reservation = object()
        owner._active_reservation = reservation
        outcome: FiPilotLocalCommitResult | None = None
        prepared: _FiPilotPreparedLocalCommit | None = None
        try:
            admitted = _run_admitted_attempt_unlocked(
                owner=owner,
                head_before=head_before,
                verification=verification,
                context=context,
                strict_profile=strict_profile,
            )
            if type(admitted) is FiPilotLocalAdmissionRejected:
                outcome = admitted
            else:
                assert type(admitted) is FiPilotAdmittedTransitionMatched
                try:
                    prepared = _prepare_fi_pilot_local_commit(
                        head_before=head_before,
                        admitted_attempt=admitted,
                    )
                except (TypeError, ValueError) as error:
                    outcome = FiPilotLocalCommitRejected(
                        code=FiPilotLocalCommitRejectionCode.SUCCESSOR_REJECTED,
                        diagnostic=(
                            "isolated FI pilot successor preparation rejected: "
                            f"{str(error) or type(error).__name__}"
                        )[:400],
                        admitted_attempt=admitted,
                        head_checkpoint_id=admitted.head_before_checkpoint_id,
                    )
                if prepared is not None:
                    try:
                        head_before.recompute_validation()
                        prepared.next_head.recompute_validation()
                        prepared.receipt.recompute_validation()
                    except (AttributeError, TypeError, ValueError):
                        outcome = FiPilotLocalCommitRejected(
                            code=(
                                FiPilotLocalCommitRejectionCode
                                .HEAD_CHANGED_BEFORE_SWAP
                            ),
                            diagnostic=(
                                "FI pilot namespace head became stale before "
                                "the isolated CAS point"
                            ),
                            admitted_attempt=admitted,
                            head_checkpoint_id=(
                                admitted.head_before_checkpoint_id
                            ),
                        )
                        prepared = None
                    if (
                        prepared is not None
                        and (
                            owner._head is not head_before
                            or not owner._matches_unlocked(expected)
                        )
                    ):
                        outcome = FiPilotLocalCommitRejected(
                            code=(
                                FiPilotLocalCommitRejectionCode
                                .HEAD_CHANGED_BEFORE_SWAP
                            ),
                            diagnostic=(
                                "FI pilot namespace head changed before the "
                                "isolated CAS point"
                            ),
                            admitted_attempt=admitted,
                            head_checkpoint_id=(
                                admitted.head_before_checkpoint_id
                            ),
                        )
                        prepared = None
        finally:
            if owner._active_reservation is not reservation:
                raise RuntimeError(
                    "FI_PILOT_COMMIT_RESERVATION_LOST: active reservation "
                    "changed inside the exact-head critical section"
                )
            owner._active_reservation = None
        if outcome is not None:
            return outcome
        if prepared is None:
            raise RuntimeError(
                "FI_PILOT_COMMIT_PREPARATION_ABSENT: no terminal or validated "
                "successor was prepared before the isolated CAS point"
            )
        # The successor and terminal are fully revalidated and reservation
        # cleanup is complete. This assignment is the final fallible-section
        # state change; only unconditional lock release and return follow it.
        owner._head = prepared.next_head
        return prepared.receipt
    finally:
        owner._lock.release()


FiPilotMainFoldPublicationResult: TypeAlias = (
    FiPilotMainFoldPublicationReceipt
    | FiPilotLocalCommitRejected
    | FiPilotLocalAdmissionRejected
)


__all__ = [
    "FI_PILOT_LOCAL_ADMISSION_POLICY_ID",
    "FI_PILOT_MAIN_FOLD_PUBLICATION_RULE_ID",
    "FiPilotAdmittedTransitionMatched",
    "FiPilotLocalAdmissionRejected",
    "FiPilotLocalAdmissionRejectionCode",
    "FiPilotLocalAdmissionResult",
    "FiPilotLocalCommitResult",
    "FiPilotLocalCommitRejected",
    "FiPilotLocalCommitRejectionCode",
    "FiPilotLocalNamespaceHeadOwner",
    "FiPilotLocalNamespaceHeadSwapReceipt",
    "FiPilotLocalNamespaceTransitionCommitted",
    "FiPilotMainFoldPublicationPrepared",
    "FiPilotMainFoldPublicationReceipt",
    "FiPilotMainFoldPublicationResult",
    "build_fi_pilot_main_fold_publication_receipt",
    "prepare_fi_pilot_main_fold_publication",
    "try_admit_and_commit_fi_pilot_transition",
    "try_admit_fi_pilot_transition",
]
