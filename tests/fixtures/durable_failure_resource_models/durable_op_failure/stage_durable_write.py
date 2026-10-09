"""Test-only model for supplied stage durable-write account inputs.

It builds account values from stage/artifact/operation inputs and optional
recovery labels. It does not write artifacts, persist attempts, or execute
recovery; labels are supplied inputs only.
"""

from dataclasses import dataclass
from typing import ClassVar, Final

from tests.fixtures.durable_failure_resource_models.durable_op_failure.protocol import (
    AttemptIdentity,
    DurableDisposition,
    DurableOpFailureAccount,
    DurableOpFailureError,
    IdempotencyBinding,
    RecoveryProcedure,
    RetryClass,
    SideEffectStatus,
    record_durable_op_attempt,
    resolve_idempotent_retry,
)
from lawvm.substrate.roots import leaf_hash

STAGE_DURABLE_WRITE_WAIST: Final[str] = "lawvm.stage_durable_write.waist.v1"
STAGE_DURABLE_WRITE_OWNER_ID: Final[str] = "lawvm.stage_durable_write.v1"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageDurableWriteSubject:
    """Family-local subject for one stage durable-write proposition."""

    stage_id: str
    artifact_root: str
    operation_kind: str
    subject_root: str = ""
    operation_root: str = ""

    def __post_init__(self) -> None:
        if type(self.stage_id) is not str or not self.stage_id.strip():
            raise DurableOpFailureError("stage_id must be non-empty text")
        if type(self.artifact_root) is not str or not self.artifact_root.strip():
            raise DurableOpFailureError("artifact_root must be non-empty text")
        if type(self.operation_kind) is not str or not self.operation_kind.strip():
            raise DurableOpFailureError("operation_kind must be non-empty text")
        subject_root = self.subject_root or leaf_hash(
            "stage_durable_write_subject",
            {
                "schema": "lawvm.stage_durable_write.subject.internal.v0",
                "owner_id": STAGE_DURABLE_WRITE_OWNER_ID,
                "stage_id": self.stage_id,
                "artifact_root": self.artifact_root,
            },
        )
        operation_root = self.operation_root or leaf_hash(
            "stage_durable_write_operation",
            {
                "schema": "lawvm.stage_durable_write.operation.internal.v0",
                "owner_id": STAGE_DURABLE_WRITE_OWNER_ID,
                "operation_kind": self.operation_kind,
                "subject_root": subject_root,
            },
        )
        object.__setattr__(self, "subject_root", subject_root)
        object.__setattr__(self, "operation_root", operation_root)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageDurableWriteOwner:
    """Test-only model owner for supplied stage durable-write account inputs.

    Its methods build account values; they do not write stage artifacts or run
    recovery.
    """

    policy_root: str
    retry_class: RetryClass = RetryClass.AT_LEAST_ONCE

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.policy_root) is not str or not self.policy_root.startswith("sha256:"):
            raise DurableOpFailureError("policy_root must be a sha256: content hash")
        if not isinstance(self.retry_class, RetryClass):
            raise DurableOpFailureError("retry_class must RetryClass")

    def _attempt(
        self, subject: StageDurableWriteSubject, *, attempt_ordinal: int
    ) -> AttemptIdentity:
        return AttemptIdentity(
            waist_id=STAGE_DURABLE_WRITE_WAIST,
            subject_root=subject.subject_root,
            operation_root=subject.operation_root,
            attempt_ordinal=attempt_ordinal,
            policy_root=self.policy_root,
        )

    def complete(
        self,
        subject: StageDurableWriteSubject,
        *,
        idempotency_key: str,
        attempt_ordinal: int = 1,
        prior_account: DurableOpFailureAccount | None = None,
    ) -> DurableOpFailureAccount:
        """Record a completed durable write under an idempotency key."""

        idempotency = IdempotencyBinding(
            key=idempotency_key,
            subject_root=subject.subject_root,
            operation_root=subject.operation_root,
        )
        return record_durable_op_attempt(
            attempt=self._attempt(subject, attempt_ordinal=attempt_ordinal),
            retry_class=self.retry_class,
            disposition=DurableDisposition.COMPLETED,
            side_effect_status=SideEffectStatus.APPLIED,
            idempotency=idempotency,
            prior_account=prior_account,
        )

    def uncertain_failure(
        self,
        subject: StageDurableWriteSubject,
        *,
        idempotency_key: str,
        attempt_ordinal: int,
        prior_account: DurableOpFailureAccount | None = None,
    ) -> DurableOpFailureAccount:
        """Record a failure that leaves side-effect completion UNKNOWN."""

        idempotency = IdempotencyBinding(
            key=idempotency_key,
            subject_root=subject.subject_root,
            operation_root=subject.operation_root,
        )
        return record_durable_op_attempt(
            attempt=self._attempt(subject, attempt_ordinal=attempt_ordinal),
            retry_class=RetryClass.UNKNOWN_UNTIL_RECOVERY,
            disposition=DurableDisposition.CANCELLED_PARTIAL,
            side_effect_status=SideEffectStatus.UNKNOWN,
            idempotency=idempotency,
            prior_account=prior_account,
        )

    def retry(
        self,
        subject: StageDurableWriteSubject,
        *,
        idempotency_key: str,
        attempt_ordinal: int,
        prior_account: DurableOpFailureAccount,
        recovery: RecoveryProcedure | None = None,
        known_bindings: tuple[IdempotencyBinding, ...] = (),
    ) -> DurableOpFailureAccount:
        """Retry the same proposition; conflict if the key binds a different subject."""

        idempotency = IdempotencyBinding(
            key=idempotency_key,
            subject_root=subject.subject_root,
            operation_root=subject.operation_root,
        )
        if prior_account.side_effect_status is SideEffectStatus.UNKNOWN:
            return record_durable_op_attempt(
                attempt=self._attempt(subject, attempt_ordinal=attempt_ordinal),
                retry_class=self.retry_class,
                disposition=DurableDisposition.COMPLETED,
                side_effect_status=SideEffectStatus.APPLIED,
                idempotency=idempotency,
                recovery=recovery,
                prior_account=prior_account,
            )
        return resolve_idempotent_retry(
            prior_account=prior_account,
            retry_attempt=self._attempt(subject, attempt_ordinal=attempt_ordinal),
            idempotency=idempotency,
            known_bindings=known_bindings,
        )
