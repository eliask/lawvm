"""Claim-specific TCB / common-cause manifest (internal evidence only).

Owns the frozen ``ClaimTcbManifest`` carrier and the neutral operation-account
pilot binding.  Does **not** own META-1 claim composition, REPLACE checker
trust-cuts, or public schema ratification.  ``authorizes_mutation`` is
permanently false on every carrier.
"""

from lawvm.core.claim_tcb.manifest import (
    OPERATION_ACCOUNT_CHECKER_MODULE,
    OPERATION_ACCOUNT_CLAIM_ID,
    OPERATION_ACCOUNT_PRODUCER_MODULE,
    SCHEMA_COMMON_CAUSE_EDGE,
    SCHEMA_COMPONENT,
    SCHEMA_EVIDENCE_ATTACHMENT,
    SCHEMA_MANIFEST,
    SHARED_CANONICAL_JSON_MODULE,
    SHARED_SEMANTIC_HASH_SYMBOL,
    ClaimTcbComponent,
    ClaimTcbError,
    ClaimTcbEvidenceAttachment,
    ClaimTcbManifest,
    CommonCauseEdge,
    ComponentTrustClass,
    DiversityStatus,
    attach_claim_tcb_evidence,
    build_operation_account_claim_tcb_manifest,
    independent_corroboration_allowed,
    producer_checker_common_cause_edges,
)

__all__ = [
    "OPERATION_ACCOUNT_CHECKER_MODULE",
    "OPERATION_ACCOUNT_CLAIM_ID",
    "OPERATION_ACCOUNT_PRODUCER_MODULE",
    "SCHEMA_COMMON_CAUSE_EDGE",
    "SCHEMA_COMPONENT",
    "SCHEMA_EVIDENCE_ATTACHMENT",
    "SCHEMA_MANIFEST",
    "SHARED_CANONICAL_JSON_MODULE",
    "SHARED_SEMANTIC_HASH_SYMBOL",
    "ClaimTcbComponent",
    "ClaimTcbError",
    "ClaimTcbEvidenceAttachment",
    "ClaimTcbManifest",
    "CommonCauseEdge",
    "ComponentTrustClass",
    "DiversityStatus",
    "attach_claim_tcb_evidence",
    "build_operation_account_claim_tcb_manifest",
    "independent_corroboration_allowed",
    "producer_checker_common_cause_edges",
]
