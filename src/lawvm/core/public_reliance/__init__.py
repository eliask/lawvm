"""Public reliance certificate owner (Pro 21e Wave D items 2, 3, 6, 7).

Owns:

* the public reliance certificate envelope;
* assumption-register root wiring into reliance identity;
* machine-checkable assumption expiry assessments;
* external checker identity + result binding;
* current / stale / historical / withdrawn reliance queries.

Does **not** own CompileDossier (D1), artifact-family lifecycle stores (D3),
or schema-owner ratification (D4).  Never mints portable mutation authority.
"""

from lawvm.core.public_reliance.assumption_expiry import (
    SCHEMA_ASSUMPTION_ASSESSMENT,
    SCHEMA_EXPIRY_PREDICATE,
    SCHEMA_WORLD_SNAPSHOT,
    AssumptionAssessment,
    AssumptionExpiryPredicate,
    AssumptionLiveStatus,
    AssumptionUniverseStatus,
    AssumptionWorldSnapshot,
    ExpiryPredicateKind,
    PublicRelianceAssumptionError,
    assess_assumption,
    assumption_assessments_root,
    blocks_clean_claim,
    evaluate_expiry_predicate,
)
from lawvm.core.public_reliance.certificate import (
    SCHEMA_CHECKER_IDENTITY,
    SCHEMA_CHECKER_RESULT,
    SCHEMA_RELIANCE_CERTIFICATE,
    PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED,
    ExternalCheckerDisposition,
    ExternalCheckerIdentity,
    ExternalCheckerResult,
    PublicRelianceCertificate,
    PublicRelianceCertificateError,
    ReliancePublicStatus,
    assert_public_reliance_not_assurance_premise,
    derive_public_status,
    mint_public_reliance_certificate,
)
from lawvm.core.public_reliance.queries import (
    SCHEMA_LIFECYCLE_EVENT,
    SCHEMA_QUERY_RESULT,
    PublicRelianceLedger,
    PublicRelianceQueryError,
    RelianceLifecycleEvent,
    RelianceLifecycleKind,
    RelianceQueryClass,
    RelianceQueryResult,
    mark_stale,
    publish_certificate,
    query_current,
    query_historical,
    query_reliance,
    query_stale,
    query_withdrawn,
    supersede,
    withdraw,
)

__all__ = [
    "SCHEMA_ASSUMPTION_ASSESSMENT",
    "SCHEMA_CHECKER_IDENTITY",
    "SCHEMA_CHECKER_RESULT",
    "SCHEMA_EXPIRY_PREDICATE",
    "SCHEMA_LIFECYCLE_EVENT",
    "SCHEMA_QUERY_RESULT",
    "SCHEMA_RELIANCE_CERTIFICATE",
    "SCHEMA_WORLD_SNAPSHOT",
    "PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED",
    "AssumptionAssessment",
    "AssumptionExpiryPredicate",
    "AssumptionLiveStatus",
    "AssumptionUniverseStatus",
    "AssumptionWorldSnapshot",
    "ExpiryPredicateKind",
    "ExternalCheckerDisposition",
    "ExternalCheckerIdentity",
    "ExternalCheckerResult",
    "PublicRelianceAssumptionError",
    "PublicRelianceCertificate",
    "PublicRelianceCertificateError",
    "PublicRelianceLedger",
    "PublicRelianceQueryError",
    "RelianceLifecycleEvent",
    "RelianceLifecycleKind",
    "ReliancePublicStatus",
    "RelianceQueryClass",
    "RelianceQueryResult",
    "assess_assumption",
    "assumption_assessments_root",
    "assert_public_reliance_not_assurance_premise",
    "blocks_clean_claim",
    "derive_public_status",
    "evaluate_expiry_predicate",
    "mark_stale",
    "mint_public_reliance_certificate",
    "publish_certificate",
    "query_current",
    "query_historical",
    "query_reliance",
    "query_stale",
    "query_withdrawn",
    "supersede",
    "withdraw",
]
