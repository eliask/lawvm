"""Canonical legal-state transition/commit owner.

Operational owner for exact-head/generation CAS, durable receipt/history
publication, typed stale-head outcomes, and crash recovery that yields a
complete old head or a complete new publication (never a state/account split).

The AF2 ``authority_verifier`` module remains a model-only scaffold and must
not be treated as this owner.  Production namespace commits route only through
:class:`LegalStateCommitStore`.  Commit success is historical recording under
this namespace CAS contract; it is not portable mutation authority, public
reliance, or legal/official finality.
"""

from lawvm.core.legal_state_commit.account import reconstruct_transition_account
from lawvm.core.legal_state_commit.carriers import (
    SCHEMA_COMMIT_BUNDLE,
    SCHEMA_COMMIT_RECEIPT,
    SCHEMA_DEPENDENCY_HEAD_REF,
    SCHEMA_HISTORY_EVENT,
    SCHEMA_NAMESPACE_HEAD,
    SCHEMA_TRANSITION_ACCOUNT,
    SCHEMA_TRANSITION_BINDING,
    LegalStateAuthorityDisposition,
    LegalStateCommitBundle,
    LegalStateCommitOutcome,
    LegalStateCommitReceipt,
    LegalStateCommitStatus,
    LegalStateDependencyHeadRef,
    LegalStateEventDisposition,
    LegalStateHistoryEventView,
    LegalStateHistoryValidity,
    LegalStateNamespaceHead,
    LegalStateRecoveredNamespace,
    LegalStateStaleHead,
    LegalStateTransitionAccount,
    LegalStateTransitionBinding,
    bundle_from_canonical_dict,
)
from lawvm.core.legal_state_commit.store import (
    COMMIT_ACTOR,
    STREAM_PREFIX,
    LegalStateCommitFault,
    LegalStateCommitFaultPhase,
    LegalStateCommitStore,
    build_commit_bundle,
)

__all__ = [
    "COMMIT_ACTOR",
    "SCHEMA_COMMIT_BUNDLE",
    "SCHEMA_COMMIT_RECEIPT",
    "SCHEMA_DEPENDENCY_HEAD_REF",
    "SCHEMA_HISTORY_EVENT",
    "SCHEMA_NAMESPACE_HEAD",
    "SCHEMA_TRANSITION_ACCOUNT",
    "SCHEMA_TRANSITION_BINDING",
    "STREAM_PREFIX",
    "LegalStateAuthorityDisposition",
    "LegalStateCommitBundle",
    "LegalStateCommitFault",
    "LegalStateCommitFaultPhase",
    "LegalStateCommitOutcome",
    "LegalStateCommitReceipt",
    "LegalStateCommitStatus",
    "LegalStateCommitStore",
    "LegalStateDependencyHeadRef",
    "LegalStateEventDisposition",
    "LegalStateHistoryEventView",
    "LegalStateHistoryValidity",
    "LegalStateNamespaceHead",
    "LegalStateRecoveredNamespace",
    "LegalStateStaleHead",
    "LegalStateTransitionAccount",
    "LegalStateTransitionBinding",
    "build_commit_bundle",
    "bundle_from_canonical_dict",
    "reconstruct_transition_account",
]
