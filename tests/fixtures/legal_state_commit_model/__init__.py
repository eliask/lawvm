"""Historical legal-state transition/commit mechanism model.

This fixture preserves an unadopted source model for bounded regression
witnesses. It is not a maintained production owner, public API, or production
qualification. Its original schemas, recipes, and mechanism behavior remain
available for tests; production adoption requires a separately ratified real
transition/store boundary and parity through that maintained seam.
"""

from .account import reconstruct_transition_account
from .carriers import (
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
from .store import (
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
