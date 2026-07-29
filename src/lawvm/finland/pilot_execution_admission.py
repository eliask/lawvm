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

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
from threading import RLock
from typing import ClassVar, TypeAlias

from lawvm.core.compile_result import StrictProfile
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedStateCheckpointV2,
    StableCaptureBoundary,
)
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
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
from lawvm.finland.pilot_repeated_shadow import (
    FiPilotDryRunTransitionVerified,
    _build_fi_pilot_shadow_request,
    _fi_pilot_transition_inputs,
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


class FiPilotLocalAdmissionRejectionCode(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INPUT_INVALID = "input_invalid"
    UPSTREAM_VERIFICATION_REJECTED = "upstream_verification_rejected"
    HEAD_BUSY = "head_busy"
    HEAD_MISMATCH = "head_mismatch"
    EXECUTION_NOT_COMPLETE = "execution_not_complete"
    ACCOUNT_CHECK_REJECTED = "account_check_rejected"
    EXPECTED_ACTUAL_MISMATCH = "expected_actual_mismatch"


class FiPilotLocalCommitRejectionCode(StrEnum):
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

    def recompute_validation(self) -> None:
        if type(self.verification) is not FiPilotDryRunTransitionVerified:
            raise TypeError(
                "verification must be exactly FiPilotDryRunTransitionVerified"
            )
        self.verification.recompute_validation()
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
class FiPilotLocalNamespaceTransitionCommitted:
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


FiPilotLocalCommitResult: TypeAlias = (
    FiPilotLocalNamespaceTransitionCommitted
    | FiPilotLocalCommitRejected
    | FiPilotLocalAdmissionRejected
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
        if type(expected) is not PinnedStateCheckpointV2:
            return False
        try:
            self._head.recompute_validation()
            live = self._head.checkpoint
            expected_id = expected.recompute_id()
            live_id = live.recompute_id()
        except (AttributeError, TypeError, ValueError):
            return False
        return (
            live_id == live.checkpoint_id
            and expected_id == expected.checkpoint_id
            and live_id == expected_id
            and live.state_namespace_id == expected.state_namespace_id
            and live.head_generation == expected.head_generation
            and live.parent_checkpoint_id == expected.parent_checkpoint_id
            and live.work_id == expected.work_id
            and live.branch_id == expected.branch_id
            and live.account_version_ref == expected.account_version_ref
            and live.scope_query_ref == expected.scope_query_ref
            and live.as_of == expected.as_of
            and live.before_state_snapshot_root
            == expected.before_state_snapshot_root
            and live.node_count == expected.node_count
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
    receipt: FiPilotLocalNamespaceTransitionCommitted

    def __post_init__(self) -> None:
        if type(self.next_head) is not _FiPilotLocalNamespaceHead:
            raise TypeError("next_head must be the exact private FI head carrier")
        if type(self.receipt) is not FiPilotLocalNamespaceTransitionCommitted:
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
    receipt = FiPilotLocalNamespaceTransitionCommitted(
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


__all__ = [
    "FI_PILOT_LOCAL_ADMISSION_POLICY_ID",
    "FiPilotAdmittedTransitionMatched",
    "FiPilotLocalAdmissionRejected",
    "FiPilotLocalAdmissionRejectionCode",
    "FiPilotLocalAdmissionResult",
    "FiPilotLocalCommitResult",
    "FiPilotLocalCommitRejected",
    "FiPilotLocalCommitRejectionCode",
    "FiPilotLocalNamespaceHeadOwner",
    "FiPilotLocalNamespaceTransitionCommitted",
    "try_admit_and_commit_fi_pilot_transition",
    "try_admit_fi_pilot_transition",
]
