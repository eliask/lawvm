"""Standalone exact whole-node REPLACE transition checker.

Consumes language-neutral detached facts (operation identity, before/after
state snapshots, receipt, declared/observed footprint, identity/address
effects) and returns a closed check result.  Checker acceptance is never
admission, portable authority, replay permission, or a serving decision.

This package must not import production apply/replay/tree_ops mutation paths,
target resolvers, or source parsers.  Production sealing adapters (FI Packet 3)
live outside this package and fail closed on non-Checked results; acceptance
here never grants mutation authority.
"""

from lawvm.core.exact_node_replace_check.carriers import (
    CHECKER_ID,
    PROTOCOL_ID,
    AddressPath,
    Checked,
    ClosedReplaceOperation,
    ExactNodeReplaceTransition,
    ExactStateSnapshot,
    IdentityAddressEffect,
    IdentityAddressEffects,
    IdentityMismatch,
    IncompletePopulation,
    InvalidInput,
    MutationFootprint,
    PayloadMismatch,
    ReceiptMismatch,
    ReplaceTransitionReceipt,
    SubjectMismatch,
    UndeclaredMutation,
)
from lawvm.core.exact_node_replace_check.check import (
    ExactNodeReplaceCheckResult,
    check_exact_node_replace_idempotent_no_write,
    check_exact_node_replace_transition,
)

__all__ = [
    "CHECKER_ID",
    "PROTOCOL_ID",
    "AddressPath",
    "Checked",
    "ClosedReplaceOperation",
    "ExactNodeReplaceCheckResult",
    "ExactNodeReplaceTransition",
    "ExactStateSnapshot",
    "IdentityAddressEffect",
    "IdentityAddressEffects",
    "IdentityMismatch",
    "IncompletePopulation",
    "InvalidInput",
    "MutationFootprint",
    "PayloadMismatch",
    "ReceiptMismatch",
    "ReplaceTransitionReceipt",
    "SubjectMismatch",
    "UndeclaredMutation",
    "check_exact_node_replace_idempotent_no_write",
    "check_exact_node_replace_transition",
]
