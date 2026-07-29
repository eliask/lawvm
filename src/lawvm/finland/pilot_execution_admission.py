"""Exact-head process-local admission for the pinned FI pilot.

This is the smallest operational local-builder boundary after the verified
dry run.  One externally created owner holds a detached namespace head,
reserves that exact ABA-safe head, performs one isolated third apply through
the maintained FI shadow executor, compares the complete checked transition
content with both verified expectations, and releases without publication.

AGENTS.md §2.6a lifecycle: stop at this single-operation, all-write,
no-migration/no-noop attempt.  Bank only exact-head admission for the isolated
attempt.  The owner must become the atomic CAS owner in the next tranche; do
not return a lease or build a registry, ledger, serializer, nonce, grant, or
portable schema around this boundary.  Replace the FI-local owner only when a
shared state-store shape has survived heterogeneous frontend falsification.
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


class FiPilotLocalAdmissionRejectionCode(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INPUT_INVALID = "input_invalid"
    UPSTREAM_VERIFICATION_REJECTED = "upstream_verification_rejected"
    HEAD_BUSY = "head_busy"
    HEAD_MISMATCH = "head_mismatch"
    EXECUTION_NOT_COMPLETE = "execution_not_complete"
    ACCOUNT_CHECK_REJECTED = "account_check_rejected"
    EXPECTED_ACTUAL_MISMATCH = "expected_actual_mismatch"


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
            or self.actual_checks.core_checks._captured_content
            is self.verification.first_checks.core_checks._captured_content
            or self.actual_checks.core_checks._captured_content
            is self.verification.second_checks.core_checks._captured_content
        ):
            raise ValueError(
                "actual checked transition graph is aliased or differs from the "
                "verified expectation"
            )


FiPilotLocalAdmissionResult: TypeAlias = (
    FiPilotAdmittedTransitionMatched | FiPilotLocalAdmissionRejected
)


class FiPilotLocalNamespaceHeadOwner:
    """Single-process owner of one detached, non-published FI pilot head."""

    __slots__ = (
        "_active_reservation",
        "_account_version_ref",
        "_as_of",
        "_branch_id",
        "_head_generation",
        "_lock",
        "_parent_checkpoint_id",
        "_scope_query_ref",
        "_snapshot",
        "_state_namespace_id",
        "_work_id",
    )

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
        if type(before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        detached = ImmutableIRStateSnapshot(
            exclusively_owned_root=before_state.to_ir_node()
        )
        checked = PinnedStateCheckpointV2(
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
        self._lock = RLock()
        self._active_reservation: object | None = None
        self._snapshot = detached
        self._state_namespace_id = checked.state_namespace_id
        self._head_generation = checked.head_generation
        self._parent_checkpoint_id = checked.parent_checkpoint_id
        self._work_id = checked.work_id
        self._branch_id = checked.branch_id
        self._account_version_ref = checked.account_version_ref
        self._scope_query_ref = checked.scope_query_ref
        self._as_of = checked.as_of

    def _checkpoint_unlocked(self) -> PinnedStateCheckpointV2:
        return PinnedStateCheckpointV2(
            before_state=self._snapshot,
            state_namespace_id=self._state_namespace_id,
            head_generation=self._head_generation,
            parent_checkpoint_id=self._parent_checkpoint_id,
            work_id=self._work_id,
            branch_id=self._branch_id,
            account_version_ref=self._account_version_ref,
            scope_query_ref=self._scope_query_ref,
            capture_boundary=StableCaptureBoundary(),
            as_of=self._as_of,
        )

    @property
    def current_checkpoint_id(self) -> str:
        with self._lock:
            return self._checkpoint_unlocked().checkpoint_id

    @property
    def current_state_root(self) -> str:
        with self._lock:
            return self._snapshot.recompute_root()

    def _matches_unlocked(self, expected: PinnedStateCheckpointV2) -> bool:
        if type(expected) is not PinnedStateCheckpointV2:
            return False
        live = self._checkpoint_unlocked()
        return (
            live.checkpoint_id == expected.checkpoint_id
            and live.state_namespace_id == expected.state_namespace_id
            and live.head_generation == expected.head_generation
            and live.parent_checkpoint_id == expected.parent_checkpoint_id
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


def _invoke_admitted_fi_pilot_attempt(
    request: FiPromotionShadowRequest,
    _registered_runner=run_fi_promotion_shadow_batch,
) -> FiPromotionShadowResult:
    """Invoke the captured FI shadow executor; callers cannot supply a callback."""

    return _registered_runner(request)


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
                checkpoint_id=owner._checkpoint_unlocked().checkpoint_id,
            )
        verification.recompute_validation()
        expected = verification.transition_context.checkpoint
        head_before = owner._checkpoint_unlocked()
        if not owner._matches_unlocked(expected):
            return _rejected(
                FiPilotLocalAdmissionRejectionCode.HEAD_MISMATCH,
                "live FI pilot namespace head differs from the verified checkpoint",
                checkpoint_id=head_before.checkpoint_id,
            )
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
                checkpoint_id=head_before.checkpoint_id,
            )
        if (
            context.id != expected_environment.statute_id
            or context.title != expected_environment.context_title
            or supplied_base_snapshot
            != expected_environment.context_base_snapshot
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
                checkpoint_id=head_before.checkpoint_id,
            )

        reservation = object()
        owner._active_reservation = reservation
        try:
            request = _build_fi_pilot_shadow_request(
                observed_input=verification.observed_input,
                join=verification.agreement.upstream_join,
                starting_snapshot=owner._snapshot,
                context=context,
                amendment_id=verification.agreement.first_result.environment.amendment_id,
                replay_mode=verification.agreement.first_result.environment.replay_mode,
                strict_profile=strict_profile,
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
                    checkpoint_id=head_before.checkpoint_id,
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
                    checkpoint_id=head_before.checkpoint_id,
                )
            inputs = _fi_pilot_transition_inputs(
                verification.agreement.upstream_join
            )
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
                    checkpoint_id=head_before.checkpoint_id,
                )
            assert type(actual_checks) is FiTransitionAccountPreflightChecked
            if (
                actual_checks != verification.first_checks
                or actual_checks != verification.second_checks
            ):
                return _rejected(
                    FiPilotLocalAdmissionRejectionCode.EXPECTED_ACTUAL_MISMATCH,
                    "actual checked transition content differs from both verified lanes",
                    checkpoint_id=head_before.checkpoint_id,
                )
            head_after = owner._checkpoint_unlocked()
            return FiPilotAdmittedTransitionMatched(
                verification=verification,
                head_before_checkpoint_id=head_before.checkpoint_id,
                head_after_checkpoint_id=head_after.checkpoint_id,
                head_generation=head_before.head_generation,
                parent_checkpoint_id=head_before.parent_checkpoint_id,
                actual_result=actual,
                actual_checks=actual_checks,
                _seal=_MATCHED_SEAL,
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


__all__ = [
    "FI_PILOT_LOCAL_ADMISSION_POLICY_ID",
    "FiPilotAdmittedTransitionMatched",
    "FiPilotLocalAdmissionRejected",
    "FiPilotLocalAdmissionRejectionCode",
    "FiPilotLocalAdmissionResult",
    "FiPilotLocalNamespaceHeadOwner",
    "try_admit_fi_pilot_transition",
]
