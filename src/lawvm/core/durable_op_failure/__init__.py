"""Shared durable-op failure / retry / idempotence account interface.

Side-effecting waists implement this shared *account* shape; they do not
share one universal operation-status enum.  Each owner binds its own
subject vocabulary and recovery procedure id.

Nonclaims: accounts never authorize replay or legal-state mutation.
"""

from lawvm.core.durable_op_failure.protocol import (
    DURABLE_OP_FAILURE_PROTOCOL_ID,
    AttemptIdentity,
    DurableDisposition,
    DurableOpFailureAccount,
    DurableOpFailureError,
    DurableOpFailureResidual,
    DurableOpFailureResidualCode,
    IdempotencyBinding,
    RecoveryProcedure,
    RetryClass,
    SideEffectStatus,
    derive_attempt_id,
    record_durable_op_attempt,
    resolve_idempotent_retry,
)
from lawvm.core.durable_op_failure.stage_durable_write import (
    STAGE_DURABLE_WRITE_OWNER_ID,
    STAGE_DURABLE_WRITE_WAIST,
    StageDurableWriteOwner,
    StageDurableWriteSubject,
)

__all__ = [
    "DURABLE_OP_FAILURE_PROTOCOL_ID",
    "STAGE_DURABLE_WRITE_OWNER_ID",
    "STAGE_DURABLE_WRITE_WAIST",
    "AttemptIdentity",
    "DurableDisposition",
    "DurableOpFailureAccount",
    "DurableOpFailureError",
    "DurableOpFailureResidual",
    "DurableOpFailureResidualCode",
    "IdempotencyBinding",
    "RecoveryProcedure",
    "RetryClass",
    "SideEffectStatus",
    "StageDurableWriteOwner",
    "StageDurableWriteSubject",
    "derive_attempt_id",
    "record_durable_op_attempt",
    "resolve_idempotent_retry",
]
