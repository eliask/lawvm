"""Test-only model for durable-operation failure and retry accounts.

The fixture evaluates attempts and recovery labels supplied by its callers.
It records model outcomes; it performs no side effects or recovery I/O and
does not implement a shared production waist.

Nonclaims: accounts never authorize replay or legal-state mutation.
"""

from tests.fixtures.durable_failure_resource_models.durable_op_failure.protocol import (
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
from tests.fixtures.durable_failure_resource_models.durable_op_failure.stage_durable_write import (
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
