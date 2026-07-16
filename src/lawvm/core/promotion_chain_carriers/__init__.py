"""Content-addressed typed carriers for LawVM's promotion-chain authorization subject."""

from .candidate import CandidateClaim
from .candidate_set import CandidateRecord, CandidateSet
from .commitments import PinnedCheckpoint, TransitionContextDescriptor
from .dossier import PromotionDossier
from .evidence import AdjudicationDecision, AuthorizationAssessment, DryRunTransitionProof
from .hashing import (
    SCHEMA_ADJUDICATION_DECISION,
    SCHEMA_AUTHORIZATION_ASSESSMENT,
    SCHEMA_CANDIDATE_CLAIM,
    SCHEMA_CANDIDATE_SET,
    SCHEMA_DRY_RUN_TRANSITION_PROOF,
    SCHEMA_EXECUTION_PERMIT,
    SCHEMA_PERMIT_MINT_RESULT,
    SCHEMA_PROMOTION_DOSSIER,
    SCHEMA_SOURCE_WITNESS_SET,
    SCHEMA_TRANSITION_CONTEXT,
    CanonicalJsonError,
    JsonValue,
    canonical_json_bytes,
    canonical_json_hash,
    content_address,
    is_content_hash,
)
from .materiality import operation_materiality_body
from .mint import mint_execution_permit
from .source_set import SourceWitnessRecord, SourceWitnessSet
from .permit import ExecutionPermit, PermitMintRejection, PermitMintResult
from .types import (
    AdjudicationStatus,
    AssessmentStatus,
    DependencyHead,
    DependencyStatus,
    DeterminismStatus,
    DryRunStatus,
    EffectiveTimeScope,
    PayloadMaterialityKind,
    PermitConsumptionSemantics,
    PermitMintRejectionCode,
    PermitMintStatus,
    PermitStatus,
    PromotionResidual,
    ProofCheckStatus,
)

__all__ = [
    "SCHEMA_ADJUDICATION_DECISION",
    "SCHEMA_AUTHORIZATION_ASSESSMENT",
    "SCHEMA_CANDIDATE_CLAIM",
    "SCHEMA_CANDIDATE_SET",
    "SCHEMA_DRY_RUN_TRANSITION_PROOF",
    "SCHEMA_EXECUTION_PERMIT",
    "SCHEMA_PERMIT_MINT_RESULT",
    "SCHEMA_PROMOTION_DOSSIER",
    "SCHEMA_SOURCE_WITNESS_SET",
    "SCHEMA_TRANSITION_CONTEXT",
    "CanonicalJsonError",
    "JsonValue",
    "canonical_json_bytes",
    "canonical_json_hash",
    "content_address",
    "is_content_hash",
    "operation_materiality_body",
    "PayloadMaterialityKind",
    "AssessmentStatus",
    "DryRunStatus",
    "ProofCheckStatus",
    "DeterminismStatus",
    "AdjudicationStatus",
    "DependencyStatus",
    "PermitStatus",
    "PermitConsumptionSemantics",
    "PermitMintStatus",
    "PermitMintRejectionCode",
    "EffectiveTimeScope",
    "DependencyHead",
    "PromotionResidual",
    "SourceWitnessRecord",
    "SourceWitnessSet",
    "CandidateRecord",
    "CandidateSet",
    "PinnedCheckpoint",
    "TransitionContextDescriptor",
    "CandidateClaim",
    "AuthorizationAssessment",
    "DryRunTransitionProof",
    "AdjudicationDecision",
    "PromotionDossier",
    "ExecutionPermit",
    "PermitMintRejection",
    "PermitMintResult",
    "mint_execution_permit",
]
