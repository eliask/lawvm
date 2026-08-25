"""Root-committed promotion dossier."""

from dataclasses import dataclass, field, is_dataclass
from typing import TypeVar

from lawvm.core.candidate_set_coverage import CandidateSetCoverage
from lawvm.core.filter_result import (
    PENDING_CONDITIONS,
    FilterResult,
    PendingItem,
    RejectedItem,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.substrate.source import (
    Availability,
    KeeperVersionHints,
    Locator,
    LogicalKind,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

from .candidate import CandidateClaim
from .candidate_set import CandidateRecord, CandidateSet
from .evidence import AdjudicationDecision, AuthorizationAssessment, DryRunTransitionProof
from .hashing import (
    JsonValue,
    SCHEMA_ADJUDICATION_DECISION,
    SCHEMA_AUTHORIZATION_ASSESSMENT,
    SCHEMA_CANDIDATE_CLAIM,
    SCHEMA_CANDIDATE_SET,
    SCHEMA_DRY_RUN_TRANSITION_PROOF,
    SCHEMA_PROMOTION_DOSSIER,
    SCHEMA_SOURCE_WITNESS_SET,
    _DOMAIN_PROMOTION_DOSSIER,
    _normalize_optional,
    _enum_values,
    _normalize_required,
    _normalize_set,
    _require_enum,
    _require_hash,
    canonical_json_hash,
    content_address,
    is_content_hash,
)
from .source_set import SourceWitnessRecord, SourceWitnessSet
from .types import (
    _DEFAULT_ALLOWED_ADJUDICATION_STATUSES,
    AdjudicationStatus,
    DependencyHead,
    EffectiveTimeScope,
    PayloadMaterialityKind,
    ProofCheckStatus,
    PromotionResidual,
    PromotionResidualDisposition,
    PermitMintRejectionCode,
    _normalize_dependencies,
)
from collections.abc import Mapping

_CANDIDATE_FIELD_INVALID_ACTUAL = "invalid_candidate_field_runtime_type"
_UNEXPECTED_RUNTIME_TYPE = "unexpected_runtime_type"

# Hostile-input reconstruction boundary: dataclass field reads and constructor
# normalization may touch caller-owned values with raising protocols.
_CARRIER_RECONSTRUCTION_FAILURES: tuple[type[BaseException], ...] = (
    AttributeError,
    KeyError,
    RecursionError,
    RuntimeError,
    TypeError,
    ValueError,
)

T = TypeVar("T")

_CarrierInstance = (
    SourceRecord
    | Locator
    | SourceManifestation
    | SourceLocatorRef
    | SourceUnit
    | KeeperVersionHints
    | SourceLaneAttempt
    | SourceLaneSelectionEvidence
    | SourceWitnessRecord
    | SourceWitnessSet
    | EffectiveTimeScope
    | DependencyHead
    | PromotionResidual
    | CandidateRecord
    | CandidateClaim
    | AuthorizationAssessment
    | DryRunTransitionProof
    | AdjudicationDecision
    | CandidateSet
    | CandidateSetCoverage
    | FilterResult
    | PendingItem
    | RejectedItem
)
_CarrierClass = type[_CarrierInstance]

# Keys include ``PromotionDossier`` (registered after the class body); keep the
# map open over ``type`` so the late registration stays assignable under ty.
_DATACLASS_INIT_FIELD_NAMES: dict[type, frozenset[str]] = {
    SourceRecord: frozenset(
        {
            "jurisdiction",
            "keeper",
            "logical_kind",
            "logical_key",
            "work_id_hint",
            "schema",
        }
    ),
    Locator: frozenset({"scheme", "value", "byte_count"}),
    SourceManifestation: frozenset(
        {
            "source_record_id",
            "raw_witness_hash",
            "media_type",
            "fetched_at",
            "locator",
            "availability",
            "keeper_version_hints",
            "supersedes_manifestation_id",
            "schema",
        }
    ),
    SourceLocatorRef: frozenset(
        {
            "jurisdiction",
            "artifact_kind",
            "source_id",
            "quote_hash",
            "normalization_policy",
            "byte_span",
        }
    ),
    SourceUnit: frozenset(
        {
            "manifestation_id",
            "source_record_id",
            "work_id",
            "source_role",
            "extraction_profile",
            "canonical_text",
            "source_locator",
            "text_profile",
            "semantic_metadata",
            "normalization_facts",
            "schema",
        }
    ),
    KeeperVersionHints: frozenset(
        {
            "etag",
            "last_modified",
            "keeper_version_label",
            "consolidation_date",
        }
    ),
    SourceLaneAttempt: frozenset(
        {"lane", "locator", "lane_attempt_status", "detail"}
    ),
    SourceLaneSelectionEvidence: frozenset(
        {
            "rule_id",
            "phase",
            "reason",
            "selected_lane",
            "attempts",
            "selected_locator",
            "blocking",
            "strict_disposition",
            "quirks_disposition",
            "detail",
        }
    ),
    SourceWitnessRecord: frozenset(
        {"source_record", "source_unit", "manifestation", "lane_selection"}
    ),
    SourceWitnessSet: frozenset(
        {"records", "source_policy_fingerprint", "residuals"}
    ),
    EffectiveTimeScope: frozenset({"valid_from", "valid_to", "recorded_at"}),
    DependencyHead: frozenset(
        {
            "dependency_id",
            "head_hash",
            "dependency_status",
            "superseded_by_head",
        }
    ),
    PromotionResidual: frozenset(
        {"code", "blocking", "open", "subject_id", "detail_hash"}
    ),
    CandidateRecord: frozenset(
        {
            "candidate_id",
            "action_family",
            "target_address",
            "target_region",
            "payload_materiality_kind",
            "payload_materiality_commitment",
            "effective_time_scope",
            "extent_commitment",
            "branch_id",
            "authority_regime",
            "jurisdiction",
            "expected_migration_paths",
            "expected_recovery_paths",
            "expected_editorial_projection_paths",
        }
    ),
    CandidateClaim: frozenset(
        {
            "source_witness_set_id",
            "candidate_set_hash",
            "candidate_id",
            "action_family",
            "target_address",
            "target_region",
            "payload_materiality_kind",
            "payload_materiality_commitment",
            "effective_time_scope",
            "extent_commitment",
            "branch_id",
            "authority_regime",
            "jurisdiction",
            "parser_lineage_id",
            "elaborator_lineage_id",
            "lowerer_lineage_id",
            "expected_migration_paths",
            "expected_recovery_paths",
            "expected_editorial_projection_paths",
            "residual_ids",
            "forbidden_shortcuts",
        }
    ),
    AuthorizationAssessment: frozenset(
        {
            "candidate_claim_id",
            "policy_id",
            "profile_id",
            "policy_profile_fingerprint",
            "authorization_status",
            "strict_disposition",
            "permissive_disposition",
            "safe_default",
            "evidence_bundle_root",
            "satisfied_clauses",
            "unsatisfied_clauses",
            "forbidden_proof_clauses",
            "forbidden_shortcuts",
        }
    ),
    DryRunTransitionProof: frozenset(
        {
            "candidate_claim_id",
            "assessment_id",
            "policy_id",
            "profile_id",
            "policy_profile_fingerprint",
            "before_state_root",
            "after_state_root",
            "resolver_binding",
            "candidate_resolution_proof_root",
            "predicted_write_receipt_ids",
            "observed_write_audit_root",
            "mutation_boundary_status",
            "occupancy_status",
            "conservation_status",
            "deterministic_runner_id",
            "determinism_status",
            "determinism_proof_root",
            "determinism_execution_count",
            "checker_equivalent_proof",
            "phase_status",
            "transition_account_root",
            "transition_account_validation_root",
            "transition_account_validation_profile_id",
            "transition_account_validation_status",
            "primitive_manifest_hash",
            "reconstruction_verification_root",
            "reconstruction_profile_id",
            "reconstruction_status",
            "transition_context_root",
            "transition_selection_id",
            "checkpoint_id",
            "target_selection_proof_root",
            "temporal_selection_proof_root",
            "predicted_migration_ids",
            "predicted_finding_ids",
            "rejected_item_ids",
        }
    ),
    AdjudicationDecision: frozenset(
        {
            "candidate_claim_id",
            "dry_run_proof_id",
            "policy_id",
            "authority_regime",
            "resolution_status",
            "comparison_manifestation_ids",
            "adjudicator_id",
            "protocol_id",
            "finding_ids",
            "dependency_heads",
            "revocation_heads",
            "residual_disposition_ids",
        }
    ),
    CandidateSet: frozenset(
        {
            "construction_family",
            "scope_id",
            "candidates",
            "coverage",
            "generator_fingerprint",
            "residuals",
        }
    ),
    CandidateSetCoverage: frozenset(
        {
            "scope_id",
            "candidate_set_kind",
            "phase",
            "rule_id",
            "reason",
            "completeness_status",
            "candidate_count",
            "candidate_ids",
            "missing_candidate_count",
            "selected_candidate_ids",
            "blocker_counts",
            "blocker_families",
            "next_promotion_allowed",
            "next_promotion_requires",
            "detail",
        }
    ),
    FilterResult: frozenset(
        {"accepted_items", "rejected_items", "pending_items"}
    ),
    PendingItem: frozenset({"item", "reason", "reason_code", "condition"}),
    RejectedItem: frozenset({"item", "reason", "reason_code", "blocking"}),
}


def _init_field_names_for_type(carrier_type: type) -> frozenset[str]:
    try:
        return _DATACLASS_INIT_FIELD_NAMES[carrier_type]
    except KeyError:
        raise TypeError(
            f"unsupported dataclass carrier type: {carrier_type.__name__}"
        ) from None


def _init_field_names_for(value: _CarrierInstance | PromotionDossier) -> frozenset[str]:
    return _init_field_names_for_type(type(value))


def _read_dataclass_init_field(value: _CarrierInstance | PromotionDossier, field_name: str) -> JsonValue | _CarrierInstance:
    if isinstance(value, PromotionDossier):
        typed = value
        if field_name == "policy_id":
            return typed.policy_id
        if field_name == "profile_id":
            return typed.profile_id
        if field_name == "policy_profile_fingerprint":
            return typed.policy_profile_fingerprint
        if field_name == "checker_id":
            return typed.checker_id
        if field_name == "code_id":
            return typed.code_id
        if field_name == "authority_regime":
            return typed.authority_regime
        if field_name == "jurisdiction":
            return typed.jurisdiction
        if field_name == "source_witness_set":
            return typed.source_witness_set
        if field_name == "candidate_set":
            return typed.candidate_set
        if field_name == "candidate_claim":
            return typed.candidate_claim
        if field_name == "authorization_assessment":
            return typed.authorization_assessment
        if field_name == "dry_run_transition_proof":
            return typed.dry_run_transition_proof
        if field_name == "adjudication_decision":
            return typed.adjudication_decision
        if field_name == "source_witness_set_id":
            return typed.source_witness_set_id
        if field_name == "candidate_set_id":
            return typed.candidate_set_id
        if field_name == "candidate_claim_id":
            return typed.candidate_claim_id
        if field_name == "assessment_id":
            return typed.assessment_id
        if field_name == "dry_run_proof_id":
            return typed.dry_run_proof_id
        if field_name == "adjudication_decision_id":
            return typed.adjudication_decision_id
        if field_name == "residuals":
            return typed.residuals
        if field_name == "finding_ids":
            return typed.finding_ids
        if field_name == "dependencies":
            return typed.dependencies
        if field_name == "revocation_heads":
            return typed.revocation_heads
        if field_name == "residual_dispositions":
            return typed.residual_dispositions
        if field_name == "allowed_adjudication_statuses":
            return typed.allowed_adjudication_statuses
        if field_name == "grants_execution_permit":
            return typed.grants_execution_permit
        if field_name == "authorizes_mutation":
            return typed.authorizes_mutation
        raise AttributeError(field_name)
    if isinstance(value, SourceRecord):
        typed = value
        if field_name == "jurisdiction":
            return typed.jurisdiction
        if field_name == "keeper":
            return typed.keeper
        if field_name == "logical_kind":
            return typed.logical_kind
        if field_name == "logical_key":
            return typed.logical_key
        if field_name == "work_id_hint":
            return typed.work_id_hint
        if field_name == "schema":
            return typed.schema
        raise AttributeError(field_name)
    if isinstance(value, Locator):
        typed = value
        if field_name == "scheme":
            return typed.scheme
        if field_name == "value":
            return typed.value
        if field_name == "byte_count":
            return typed.byte_count
        raise AttributeError(field_name)
    if isinstance(value, SourceManifestation):
        typed = value
        if field_name == "source_record_id":
            return typed.source_record_id
        if field_name == "raw_witness_hash":
            return typed.raw_witness_hash
        if field_name == "media_type":
            return typed.media_type
        if field_name == "fetched_at":
            return typed.fetched_at
        if field_name == "locator":
            return typed.locator
        if field_name == "availability":
            return typed.availability
        if field_name == "keeper_version_hints":
            return typed.keeper_version_hints
        if field_name == "supersedes_manifestation_id":
            return typed.supersedes_manifestation_id
        if field_name == "schema":
            return typed.schema
        raise AttributeError(field_name)
    if isinstance(value, SourceLocatorRef):
        typed = value
        if field_name == "jurisdiction":
            return typed.jurisdiction
        if field_name == "artifact_kind":
            return typed.artifact_kind
        if field_name == "source_id":
            return typed.source_id
        if field_name == "quote_hash":
            return typed.quote_hash
        if field_name == "normalization_policy":
            return typed.normalization_policy
        if field_name == "byte_span":
            return typed.byte_span
        raise AttributeError(field_name)
    if isinstance(value, SourceUnit):
        typed = value
        if field_name == "manifestation_id":
            return typed.manifestation_id
        if field_name == "source_record_id":
            return typed.source_record_id
        if field_name == "work_id":
            return typed.work_id
        if field_name == "source_role":
            return typed.source_role
        if field_name == "extraction_profile":
            return typed.extraction_profile
        if field_name == "canonical_text":
            return typed.canonical_text
        if field_name == "source_locator":
            return typed.source_locator
        if field_name == "text_profile":
            return typed.text_profile
        if field_name == "semantic_metadata":
            return typed.semantic_metadata
        if field_name == "normalization_facts":
            return typed.normalization_facts
        if field_name == "schema":
            return typed.schema
        raise AttributeError(field_name)
    if isinstance(value, KeeperVersionHints):
        typed = value
        if field_name == "etag":
            return typed.etag
        if field_name == "last_modified":
            return typed.last_modified
        if field_name == "keeper_version_label":
            return typed.keeper_version_label
        if field_name == "consolidation_date":
            return typed.consolidation_date
        raise AttributeError(field_name)
    if isinstance(value, SourceLaneAttempt):
        typed = value
        if field_name == "lane":
            return typed.lane
        if field_name == "locator":
            return typed.locator
        if field_name == "lane_attempt_status":
            return typed.lane_attempt_status
        if field_name == "detail":
            return typed.detail
        raise AttributeError(field_name)
    if isinstance(value, SourceLaneSelectionEvidence):
        typed = value
        if field_name == "rule_id":
            return typed.rule_id
        if field_name == "phase":
            return typed.phase
        if field_name == "reason":
            return typed.reason
        if field_name == "selected_lane":
            return typed.selected_lane
        if field_name == "attempts":
            return typed.attempts
        if field_name == "selected_locator":
            return typed.selected_locator
        if field_name == "blocking":
            return typed.blocking
        if field_name == "strict_disposition":
            return typed.strict_disposition
        if field_name == "quirks_disposition":
            return typed.quirks_disposition
        if field_name == "detail":
            return typed.detail
        raise AttributeError(field_name)
    if isinstance(value, SourceWitnessRecord):
        typed = value
        if field_name == "source_record":
            return typed.source_record
        if field_name == "source_unit":
            return typed.source_unit
        if field_name == "manifestation":
            return typed.manifestation
        if field_name == "lane_selection":
            return typed.lane_selection
        raise AttributeError(field_name)
    if isinstance(value, SourceWitnessSet):
        typed = value
        if field_name == "records":
            return typed.records
        if field_name == "source_policy_fingerprint":
            return typed.source_policy_fingerprint
        if field_name == "residuals":
            return typed.residuals
        raise AttributeError(field_name)
    if isinstance(value, EffectiveTimeScope):
        typed = value
        if field_name == "valid_from":
            return typed.valid_from
        if field_name == "valid_to":
            return typed.valid_to
        if field_name == "recorded_at":
            return typed.recorded_at
        raise AttributeError(field_name)
    if isinstance(value, DependencyHead):
        typed = value
        if field_name == "dependency_id":
            return typed.dependency_id
        if field_name == "head_hash":
            return typed.head_hash
        if field_name == "dependency_status":
            return typed.dependency_status
        if field_name == "superseded_by_head":
            return typed.superseded_by_head
        raise AttributeError(field_name)
    if isinstance(value, PromotionResidual):
        typed = value
        if field_name == "code":
            return typed.code
        if field_name == "blocking":
            return typed.blocking
        if field_name == "open":
            return typed.open
        if field_name == "subject_id":
            return typed.subject_id
        if field_name == "detail_hash":
            return typed.detail_hash
        raise AttributeError(field_name)
    if isinstance(value, CandidateRecord):
        typed = value
        if field_name == "candidate_id":
            return typed.candidate_id
        if field_name == "action_family":
            return typed.action_family
        if field_name == "target_address":
            return typed.target_address
        if field_name == "target_region":
            return typed.target_region
        if field_name == "payload_materiality_kind":
            return typed.payload_materiality_kind
        if field_name == "payload_materiality_commitment":
            return typed.payload_materiality_commitment
        if field_name == "effective_time_scope":
            return typed.effective_time_scope
        if field_name == "extent_commitment":
            return typed.extent_commitment
        if field_name == "branch_id":
            return typed.branch_id
        if field_name == "authority_regime":
            return typed.authority_regime
        if field_name == "jurisdiction":
            return typed.jurisdiction
        if field_name == "expected_migration_paths":
            return typed.expected_migration_paths
        if field_name == "expected_recovery_paths":
            return typed.expected_recovery_paths
        if field_name == "expected_editorial_projection_paths":
            return typed.expected_editorial_projection_paths
        raise AttributeError(field_name)
    if isinstance(value, CandidateClaim):
        typed = value
        if field_name == "source_witness_set_id":
            return typed.source_witness_set_id
        if field_name == "candidate_set_hash":
            return typed.candidate_set_hash
        if field_name == "candidate_id":
            return typed.candidate_id
        if field_name == "action_family":
            return typed.action_family
        if field_name == "target_address":
            return typed.target_address
        if field_name == "target_region":
            return typed.target_region
        if field_name == "payload_materiality_kind":
            return typed.payload_materiality_kind
        if field_name == "payload_materiality_commitment":
            return typed.payload_materiality_commitment
        if field_name == "effective_time_scope":
            return typed.effective_time_scope
        if field_name == "extent_commitment":
            return typed.extent_commitment
        if field_name == "branch_id":
            return typed.branch_id
        if field_name == "authority_regime":
            return typed.authority_regime
        if field_name == "jurisdiction":
            return typed.jurisdiction
        if field_name == "parser_lineage_id":
            return typed.parser_lineage_id
        if field_name == "elaborator_lineage_id":
            return typed.elaborator_lineage_id
        if field_name == "lowerer_lineage_id":
            return typed.lowerer_lineage_id
        if field_name == "expected_migration_paths":
            return typed.expected_migration_paths
        if field_name == "expected_recovery_paths":
            return typed.expected_recovery_paths
        if field_name == "expected_editorial_projection_paths":
            return typed.expected_editorial_projection_paths
        if field_name == "residual_ids":
            return typed.residual_ids
        if field_name == "forbidden_shortcuts":
            return typed.forbidden_shortcuts
        if field_name == "authorizes_mutation":
            return typed.authorizes_mutation
        raise AttributeError(field_name)
    if isinstance(value, AuthorizationAssessment):
        typed = value
        if field_name == "candidate_claim_id":
            return typed.candidate_claim_id
        if field_name == "policy_id":
            return typed.policy_id
        if field_name == "profile_id":
            return typed.profile_id
        if field_name == "policy_profile_fingerprint":
            return typed.policy_profile_fingerprint
        if field_name == "authorization_status":
            return typed.authorization_status
        if field_name == "strict_disposition":
            return typed.strict_disposition
        if field_name == "permissive_disposition":
            return typed.permissive_disposition
        if field_name == "safe_default":
            return typed.safe_default
        if field_name == "evidence_bundle_root":
            return typed.evidence_bundle_root
        if field_name == "satisfied_clauses":
            return typed.satisfied_clauses
        if field_name == "unsatisfied_clauses":
            return typed.unsatisfied_clauses
        if field_name == "forbidden_proof_clauses":
            return typed.forbidden_proof_clauses
        if field_name == "forbidden_shortcuts":
            return typed.forbidden_shortcuts
        if field_name == "grants_execution_permit":
            return typed.grants_execution_permit
        if field_name == "authorizes_mutation":
            return typed.authorizes_mutation
        raise AttributeError(field_name)
    if isinstance(value, DryRunTransitionProof):
        typed = value
        if field_name == "candidate_claim_id":
            return typed.candidate_claim_id
        if field_name == "assessment_id":
            return typed.assessment_id
        if field_name == "policy_id":
            return typed.policy_id
        if field_name == "profile_id":
            return typed.profile_id
        if field_name == "policy_profile_fingerprint":
            return typed.policy_profile_fingerprint
        if field_name == "before_state_root":
            return typed.before_state_root
        if field_name == "after_state_root":
            return typed.after_state_root
        if field_name == "resolver_binding":
            return typed.resolver_binding
        if field_name == "candidate_resolution_proof_root":
            return typed.candidate_resolution_proof_root
        if field_name == "predicted_write_receipt_ids":
            return typed.predicted_write_receipt_ids
        if field_name == "observed_write_audit_root":
            return typed.observed_write_audit_root
        if field_name == "mutation_boundary_status":
            return typed.mutation_boundary_status
        if field_name == "occupancy_status":
            return typed.occupancy_status
        if field_name == "conservation_status":
            return typed.conservation_status
        if field_name == "deterministic_runner_id":
            return typed.deterministic_runner_id
        if field_name == "determinism_status":
            return typed.determinism_status
        if field_name == "determinism_proof_root":
            return typed.determinism_proof_root
        if field_name == "determinism_execution_count":
            return typed.determinism_execution_count
        if field_name == "checker_equivalent_proof":
            return typed.checker_equivalent_proof
        if field_name == "phase_status":
            return typed.phase_status
        if field_name == "transition_account_root":
            return typed.transition_account_root
        if field_name == "transition_account_validation_root":
            return typed.transition_account_validation_root
        if field_name == "transition_account_validation_profile_id":
            return typed.transition_account_validation_profile_id
        if field_name == "transition_account_validation_status":
            return typed.transition_account_validation_status
        if field_name == "primitive_manifest_hash":
            return typed.primitive_manifest_hash
        if field_name == "reconstruction_verification_root":
            return typed.reconstruction_verification_root
        if field_name == "reconstruction_profile_id":
            return typed.reconstruction_profile_id
        if field_name == "reconstruction_status":
            return typed.reconstruction_status
        if field_name == "transition_context_root":
            return typed.transition_context_root
        if field_name == "transition_selection_id":
            return typed.transition_selection_id
        if field_name == "checkpoint_id":
            return typed.checkpoint_id
        if field_name == "target_selection_proof_root":
            return typed.target_selection_proof_root
        if field_name == "temporal_selection_proof_root":
            return typed.temporal_selection_proof_root
        if field_name == "predicted_migration_ids":
            return typed.predicted_migration_ids
        if field_name == "predicted_finding_ids":
            return typed.predicted_finding_ids
        if field_name == "rejected_item_ids":
            return typed.rejected_item_ids
        if field_name == "commits_state":
            return typed.commits_state
        if field_name == "grants_execution_permit":
            return typed.grants_execution_permit
        if field_name == "authorizes_mutation":
            return typed.authorizes_mutation
        raise AttributeError(field_name)
    if isinstance(value, AdjudicationDecision):
        typed = value
        if field_name == "candidate_claim_id":
            return typed.candidate_claim_id
        if field_name == "dry_run_proof_id":
            return typed.dry_run_proof_id
        if field_name == "policy_id":
            return typed.policy_id
        if field_name == "authority_regime":
            return typed.authority_regime
        if field_name == "resolution_status":
            return typed.resolution_status
        if field_name == "comparison_manifestation_ids":
            return typed.comparison_manifestation_ids
        if field_name == "adjudicator_id":
            return typed.adjudicator_id
        if field_name == "protocol_id":
            return typed.protocol_id
        if field_name == "finding_ids":
            return typed.finding_ids
        if field_name == "dependency_heads":
            return typed.dependency_heads
        if field_name == "revocation_heads":
            return typed.revocation_heads
        if field_name == "residual_disposition_ids":
            return typed.residual_disposition_ids
        if field_name == "grants_execution_permit":
            return typed.grants_execution_permit
        if field_name == "authorizes_mutation":
            return typed.authorizes_mutation
        raise AttributeError(field_name)
    if isinstance(value, CandidateSetCoverage):
        typed = value
        if field_name == "scope_id":
            return typed.scope_id
        if field_name == "candidate_set_kind":
            return typed.candidate_set_kind
        if field_name == "phase":
            return typed.phase
        if field_name == "rule_id":
            return typed.rule_id
        if field_name == "reason":
            return typed.reason
        if field_name == "completeness_status":
            return typed.completeness_status
        if field_name == "candidate_count":
            return typed.candidate_count
        if field_name == "candidate_ids":
            return typed.candidate_ids
        if field_name == "missing_candidate_count":
            return typed.missing_candidate_count
        if field_name == "selected_candidate_ids":
            return typed.selected_candidate_ids
        if field_name == "blocker_counts":
            return typed.blocker_counts
        if field_name == "blocker_families":
            return typed.blocker_families
        if field_name == "next_promotion_allowed":
            return typed.next_promotion_allowed
        if field_name == "next_promotion_requires":
            return typed.next_promotion_requires
        if field_name == "detail":
            return typed.detail
        raise AttributeError(field_name)
    if isinstance(value, FilterResult):
        typed = value
        if field_name == "accepted_items":
            return typed.accepted_items
        if field_name == "rejected_items":
            return typed.rejected_items
        if field_name == "pending_items":
            return typed.pending_items
        raise AttributeError(field_name)
    if isinstance(value, PendingItem):
        typed = value
        if field_name == "item":
            return typed.item
        if field_name == "reason":
            return typed.reason
        if field_name == "reason_code":
            return typed.reason_code
        if field_name == "condition":
            return typed.condition
        raise AttributeError(field_name)
    if isinstance(value, RejectedItem):
        typed = value
        if field_name == "item":
            return typed.item
        if field_name == "reason":
            return typed.reason
        if field_name == "reason_code":
            return typed.reason_code
        if field_name == "blocking":
            return typed.blocking
        raise AttributeError(field_name)
    if isinstance(value, CandidateSet):
        typed = value
        if field_name == "construction_family":
            return typed.construction_family
        if field_name == "scope_id":
            return typed.scope_id
        if field_name == "candidates":
            return typed.candidates
        if field_name == "coverage":
            return typed.coverage
        if field_name == "generator_fingerprint":
            return typed.generator_fingerprint
        if field_name == "residuals":
            return typed.residuals
        raise AttributeError(field_name)
    raise TypeError(f'unsupported dataclass carrier: {type(value).__name__}')

def _dataclass_init_field_map(value: _CarrierInstance | PromotionDossier) -> Mapping[str, JsonValue]:
    if not is_dataclass(value):
        raise TypeError(f'expected dataclass instance, got {type(value).__name__}')
    return {
        name: _read_dataclass_init_field(value, name)
        for name in _init_field_names_for(value)
    }

@dataclass(frozen=True, slots=True, match_args=False)
class FirstLinkValidationResult:
    """Non-authorizing structural result for source/set/selected-claim binding."""

    rejection_code: PermitMintRejectionCode | None
    carrier: str = ""
    reason: str = ""
    expected: str = ""
    actual: str = ""

    grants_execution_permit = False
    authorizes_mutation = False

    @property
    def valid(self) -> bool:
        return self.rejection_code is None


def _first_link_rejection(
    code: PermitMintRejectionCode,
    reason: str,
    *,
    carrier: str,
    expected: str = "",
    actual: str = "",
) -> FirstLinkValidationResult:
    return FirstLinkValidationResult(
        rejection_code=code,
        carrier=carrier,
        reason=reason,
        expected=expected,
        actual=actual,
    )


def _validate_downstream_promotion_bindings(
    dossier: PromotionDossier,
    claim: CandidateClaim,
) -> FirstLinkValidationResult:
    """Validate the already-present downstream links without granting authority.

    The first-link boundary historically checked the source/candidate/claim
    graph and only compared adjudication dependency heads.  That left a
    complete dossier able to carry a stale assessment, dry-run proof, or
    adjudication decision while still returning ``valid``.  This checker owns
    the content-address and exact-subject links that are available at the
    neutral dossier waist.  Live account/validation/reconstruction roots are
    checked against their producing objects by the frontend admission seam;
    here we ensure the dossier cannot silently splice a different downstream
    chain into the selected claim.
    """

    claim_id = claim.recompute_id()
    assessment = dossier.authorization_assessment
    proof = dossier.dry_run_transition_proof
    decision = dossier.adjudication_decision

    if assessment is not None:
        assessment_id = assessment.recompute_id()
        if assessment.assessment_id != assessment_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "authorization assessment id differs from live canonical content",
                carrier="authorization_assessment.assessment_id",
                expected=assessment_id,
                actual=assessment.assessment_id,
            )
        if dossier.assessment_id != assessment_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "dossier assessment reference differs from live assessment content",
                carrier="assessment_id",
                expected=assessment_id,
                actual=dossier.assessment_id,
            )
        if assessment.candidate_claim_id != claim_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "authorization assessment does not bind the selected claim",
                carrier="authorization_assessment.candidate_claim_id",
                expected=claim_id,
                actual=assessment.candidate_claim_id,
            )
        if (
            assessment.policy_id != dossier.policy_id
            or assessment.profile_id != dossier.profile_id
            or assessment.policy_profile_fingerprint
            != dossier.policy_profile_fingerprint
        ):
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "authorization assessment policy binding differs from dossier policy",
                carrier="authorization_assessment.policy_binding",
                expected=(
                    f"{dossier.policy_id};{dossier.profile_id};"
                    f"{dossier.policy_profile_fingerprint}"
                ),
                actual=(
                    f"{assessment.policy_id};{assessment.profile_id};"
                    f"{assessment.policy_profile_fingerprint}"
                ),
            )

    if proof is not None:
        proof_id = proof.recompute_id()
        if proof.dry_run_proof_id != proof_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "dry-run proof id differs from live canonical content",
                carrier="dry_run_transition_proof.dry_run_proof_id",
                expected=proof_id,
                actual=proof.dry_run_proof_id,
            )
        if dossier.dry_run_proof_id != proof_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "dossier dry-run proof reference differs from live proof content",
                carrier="dry_run_proof_id",
                expected=proof_id,
                actual=dossier.dry_run_proof_id,
            )
        if proof.candidate_claim_id != claim_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "dry-run proof does not bind the selected claim",
                carrier="dry_run_transition_proof.candidate_claim_id",
                expected=claim_id,
                actual=proof.candidate_claim_id,
            )
        if assessment is not None:
            if proof.assessment_id != assessment.assessment_id:
                return _first_link_rejection(
                    PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                    "dry-run proof does not bind the dossier assessment",
                    carrier="dry_run_transition_proof.assessment_id",
                    expected=assessment.assessment_id,
                    actual=proof.assessment_id,
                )
            if (
                proof.policy_id != assessment.policy_id
                or proof.profile_id != assessment.profile_id
                or proof.policy_profile_fingerprint
                != assessment.policy_profile_fingerprint
            ):
                return _first_link_rejection(
                    PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                    "dry-run proof policy binding differs from assessment policy",
                    carrier="dry_run_transition_proof.policy_binding",
                    expected=(
                        f"{assessment.policy_id};{assessment.profile_id};"
                        f"{assessment.policy_profile_fingerprint}"
                    ),
                    actual=(
                        f"{proof.policy_id};{proof.profile_id};"
                        f"{proof.policy_profile_fingerprint}"
                    ),
                )
        else:
            if proof.assessment_id != dossier.assessment_id:
                return _first_link_rejection(
                    PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                    "dry-run proof assessment reference has no dossier carrier",
                    carrier="dry_run_transition_proof.assessment_id",
                    expected=dossier.assessment_id,
                    actual=proof.assessment_id,
                )

        if (
            proof.transition_account_validation_status is ProofCheckStatus.CLEAN
            and not all(
                (
                    proof.transition_account_root,
                    proof.transition_account_validation_root,
                    proof.transition_account_validation_profile_id,
                )
            )
        ):
            return _first_link_rejection(
                PermitMintRejectionCode.DRY_RUN_CHECK_NOT_CLEAN,
                "clean transition-account validation requires all bound roots",
                carrier="dry_run_transition_proof.transition_account_validation",
                expected="account_root;validation_root;profile_id",
                actual="incomplete",
            )
        if (
            proof.reconstruction_status is ProofCheckStatus.CLEAN
            and not all(
                (
                    proof.primitive_manifest_hash,
                    proof.reconstruction_verification_root,
                    proof.reconstruction_profile_id,
                )
            )
        ):
            return _first_link_rejection(
                PermitMintRejectionCode.DRY_RUN_CHECK_NOT_CLEAN,
                "clean reconstruction requires all bound roots",
                carrier="dry_run_transition_proof.reconstruction",
                expected="primitive_manifest;verification_root;profile_id",
                actual="incomplete",
            )

    if decision is not None:
        decision_id = decision.recompute_id()
        if decision.adjudication_decision_id != decision_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "adjudication decision id differs from live canonical content",
                carrier="adjudication_decision.adjudication_decision_id",
                expected=decision_id,
                actual=decision.adjudication_decision_id,
            )
        if dossier.adjudication_decision_id != decision_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "dossier adjudication reference differs from live decision content",
                carrier="adjudication_decision_id",
                expected=decision_id,
                actual=dossier.adjudication_decision_id,
            )
        if decision.candidate_claim_id != claim_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "adjudication decision does not bind the selected claim",
                carrier="adjudication_decision.candidate_claim_id",
                expected=claim_id,
                actual=decision.candidate_claim_id,
            )
        if proof is None or decision.dry_run_proof_id != proof.dry_run_proof_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "adjudication decision does not bind the dossier dry-run proof",
                carrier="adjudication_decision.dry_run_proof_id",
                expected=proof.dry_run_proof_id if proof is not None else "missing_proof",
                actual=decision.dry_run_proof_id,
            )
        if decision.policy_id != dossier.policy_id:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "adjudication decision policy differs from dossier policy",
                carrier="adjudication_decision.policy_id",
                expected=dossier.policy_id,
                actual=decision.policy_id,
            )
        if decision.authority_regime != dossier.authority_regime:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "adjudication decision authority regime differs from dossier",
                carrier="adjudication_decision.authority_regime",
                expected=dossier.authority_regime,
                actual=decision.authority_regime,
            )

    return FirstLinkValidationResult(rejection_code=None)


def _first_link_graph_type_mismatch(
    source_set: SourceWitnessSet,
    candidate_set: CandidateSet,
    claim: CandidateClaim,
) -> tuple[str, str, str] | None:
    """Return the first non-exact method-bearing node without invoking it."""

    def _mismatch(path: str, value: T, exact_type: type[T]) -> tuple[str, str, str] | None:
        if type(value) is exact_type:
            return None
        return path, exact_type.__name__, _UNEXPECTED_RUNTIME_TYPE

    def _string_sequence_mismatch(path: str, value: tuple[str, ...]) -> tuple[str, str, str] | None:
        found = _mismatch(path, value, tuple)
        if found is not None:
            return found
        for index, item in enumerate(value):
            found = _mismatch(f"{path}[{index}]", item, str)
            if found is not None:
                return found
        return None

    def _candidate_shape_mismatch(
        path: str, candidate: CandidateClaim | CandidateRecord
    ) -> tuple[str, str, str] | None:
        if type(candidate) is CandidateClaim:
            claim = candidate
            string_field_pairs: tuple[tuple[str, str], ...] = (
                ("source_witness_set_id", claim.source_witness_set_id),
                ("candidate_set_hash", claim.candidate_set_hash),
                ("candidate_id", claim.candidate_id),
                ("action_family", claim.action_family),
                ("payload_materiality_commitment", claim.payload_materiality_commitment),
                ("extent_commitment", claim.extent_commitment),
                ("branch_id", claim.branch_id),
                ("authority_regime", claim.authority_regime),
                ("jurisdiction", claim.jurisdiction),
                ("target_region_commitment", claim.target_region_commitment),
                ("operation_materiality_commitment", claim.operation_materiality_commitment),
                ("parser_lineage_id", claim.parser_lineage_id),
                ("elaborator_lineage_id", claim.elaborator_lineage_id),
                ("lowerer_lineage_id", claim.lowerer_lineage_id),
                ("candidate_claim_id", claim.candidate_claim_id),
            )
        else:
            if type(candidate) is not CandidateRecord:
                return path, "CandidateClaim_or_CandidateRecord", _UNEXPECTED_RUNTIME_TYPE
            record = candidate
            string_field_pairs = (
                ("candidate_id", record.candidate_id),
                ("action_family", record.action_family),
                ("payload_materiality_commitment", record.payload_materiality_commitment),
                ("extent_commitment", record.extent_commitment),
                ("branch_id", record.branch_id),
                ("authority_regime", record.authority_regime),
                ("jurisdiction", record.jurisdiction),
                ("target_region_commitment", record.target_region_commitment),
                ("operation_materiality_commitment", record.operation_materiality_commitment),
                ("candidate_record_leaf_hash", record.candidate_record_leaf_hash),
            )
        for field_name, field_value in string_field_pairs:
            found = mismatch(
                f"{path}.{field_name}",
                field_value,
                str,
            )
            if found is not None:
                return found
        for field_name, field_value in (
            ("target_region", candidate.target_region),
            ("expected_migration_paths", candidate.expected_migration_paths),
            ("expected_recovery_paths", candidate.expected_recovery_paths),
            ("expected_editorial_projection_paths", candidate.expected_editorial_projection_paths),
        ):
            found = string_sequence_mismatch(f"{path}.{field_name}", field_value)
            if found is not None:
                return found
        if type(candidate) is CandidateClaim:
            claim = candidate
            for field_name, field_value in (
                ("residual_ids", claim.residual_ids),
                ("forbidden_shortcuts", claim.forbidden_shortcuts),
            ):
                found = string_sequence_mismatch(f"{path}.{field_name}", field_value)
                if found is not None:
                    return found
        found = mismatch(f"{path}.target_address", candidate.target_address, tuple)
        if found is not None:
            return found
        for index, pair in enumerate(candidate.target_address):
            found = mismatch(f"{path}.target_address[{index}]", pair, tuple)
            if found is not None:
                return found
            if len(pair) != 2:
                return (
                    f"{path}.target_address[{index}]",
                    "two_string_address_components",
                    "invalid_arity",
                )
            for component_index, component in enumerate(pair):
                found = mismatch(
                    f"{path}.target_address[{index}][{component_index}]",
                    component,
                    str,
                )
                if found is not None:
                    return found
        found = mismatch(
            f"{path}.effective_time_scope",
            candidate.effective_time_scope,
            EffectiveTimeScope,
        )
        if found is not None:
            return found
        scope = candidate.effective_time_scope
        for field_name, field_value in (
            ("valid_from", scope.valid_from),
            ("valid_to", scope.valid_to),
            ("recorded_at", scope.recorded_at),
        ):
            found = mismatch(
                f"{path}.effective_time_scope.{field_name}",
                field_value,
                str,
            )
            if found is not None:
                return found
        found = mismatch(
            f"{path}.payload_materiality_kind",
            candidate.payload_materiality_kind,
            PayloadMaterialityKind,
        )
        if found is not None:
            return found
        kind = candidate.payload_materiality_kind
        raw_value = kind.value
        if type(raw_value) is not str or PayloadMaterialityKind._value2member_map_.get(raw_value) is not kind:
            return (
                f"{path}.payload_materiality_kind",
                "registered_PayloadMaterialityKind",
                "unregistered_enum_member",
            )
        return None

    mismatch = _mismatch
    string_sequence_mismatch = _string_sequence_mismatch
    candidate_shape_mismatch = _candidate_shape_mismatch

    for path, value, exact_type in (
        ("source_witness_set", source_set, SourceWitnessSet),
        ("candidate_set", candidate_set, CandidateSet),
        ("candidate_claim", claim, CandidateClaim),
    ):
        found = mismatch(path, value, exact_type)
        if found is not None:
            return found
    found = candidate_shape_mismatch("candidate_claim", claim)
    if found is not None:
        path, expected, _actual = found
        return path, expected, _CANDIDATE_FIELD_INVALID_ACTUAL
    for path, value in (
        ("source_witness_set.records", source_set.records),
        ("source_witness_set.residuals", source_set.residuals),
        ("source_witness_set.all_residuals", source_set.all_residuals),
        ("candidate_set.residuals", candidate_set.residuals),
        ("candidate_set.all_residuals", candidate_set.all_residuals),
    ):
        found = mismatch(path, value, tuple)
        if found is not None:
            return found
    for path, value, exact_type in (
        ("candidate_set.candidates", candidate_set.candidates, FilterResult),
        ("candidate_set.coverage", candidate_set.coverage, CandidateSetCoverage),
    ):
        found = mismatch(path, value, exact_type)
        if found is not None:
            return found
    for path, value in (
        ("candidate_set.candidates.accepted_items", candidate_set.candidates.accepted_items),
        ("candidate_set.candidates.rejected_items", candidate_set.candidates.rejected_items),
        ("candidate_set.candidates.pending_items", candidate_set.candidates.pending_items),
    ):
        found = mismatch(path, value, tuple)
        if found is not None:
            return found
    for path, value, exact_type in (
        (
            "candidate_claim.effective_time_scope",
            claim.effective_time_scope,
            EffectiveTimeScope,
        ),
        (
            "candidate_claim.payload_materiality_kind",
            claim.payload_materiality_kind,
            PayloadMaterialityKind,
        ),
    ):
        found = mismatch(path, value, exact_type)
        if found is not None:
            return found
    for path, value in (
        ("candidate_set.coverage.blocker_counts", candidate_set.coverage.blocker_counts),
        ("candidate_set.coverage.detail", candidate_set.coverage.detail),
    ):
        found = mismatch(path, value, FrozenDict)
        if found is not None:
            return found
    coverage = candidate_set.coverage
    for path, value, exact_type in (
        ("candidate_set.coverage.scope_id", coverage.scope_id, str),
        ("candidate_set.coverage.candidate_set_kind", coverage.candidate_set_kind, str),
        ("candidate_set.coverage.phase", coverage.phase, str),
        ("candidate_set.coverage.rule_id", coverage.rule_id, str),
        ("candidate_set.coverage.reason", coverage.reason, str),
        ("candidate_set.coverage.completeness_status", coverage.completeness_status, str),
        ("candidate_set.coverage.candidate_count", coverage.candidate_count, int),
        ("candidate_set.coverage.missing_candidate_count", coverage.missing_candidate_count, int),
        ("candidate_set.coverage.next_promotion_allowed", coverage.next_promotion_allowed, bool),
        ("candidate_set.coverage.candidate_ids", coverage.candidate_ids, tuple),
        ("candidate_set.coverage.selected_candidate_ids", coverage.selected_candidate_ids, tuple),
        ("candidate_set.coverage.blocker_families", coverage.blocker_families, tuple),
        ("candidate_set.coverage.next_promotion_requires", coverage.next_promotion_requires, tuple),
    ):
        found = mismatch(path, value, exact_type)
        if found is not None:
            return found
    string_sequences = (
        ("candidate_set.coverage.candidate_ids", coverage.candidate_ids),
        ("candidate_set.coverage.selected_candidate_ids", coverage.selected_candidate_ids),
        ("candidate_set.coverage.blocker_families", coverage.blocker_families),
        ("candidate_set.coverage.next_promotion_requires", coverage.next_promotion_requires),
    )
    for path, values in string_sequences:
        for index, value in enumerate(values):
            found = mismatch(f"{path}[{index}]", value, str)
            if found is not None:
                return found
    for key, value in coverage.blocker_counts.items():
        found = mismatch("candidate_set.coverage.blocker_counts.key", key, str)
        if found is not None:
            return found
        found = mismatch(
            f"candidate_set.coverage.blocker_counts[{key}]",
            value,
            int,
        )
        if found is not None:
            return found
    for index, residual in enumerate(source_set.residuals):
        found = mismatch(
            f"source_witness_set.residuals[{index}]",
            residual,
            PromotionResidual,
        )
        if found is not None:
            return found
    for index, residual in enumerate(source_set.all_residuals):
        found = mismatch(
            f"source_witness_set.all_residuals[{index}]",
            residual,
            PromotionResidual,
        )
        if found is not None:
            return found
    for record_index, record in enumerate(source_set.records):
        prefix = f"source_witness_set.records[{record_index}]"
        found = mismatch(prefix, record, SourceWitnessRecord)
        if found is not None:
            return found
        for path, value, exact_type in (
            (f"{prefix}.source_record", record.source_record, SourceRecord),
            (f"{prefix}.source_unit", record.source_unit, SourceUnit),
            (f"{prefix}.manifestation", record.manifestation, SourceManifestation),
            (
                f"{prefix}.lane_selection",
                record.lane_selection,
                SourceLaneSelectionEvidence,
            ),
        ):
            found = mismatch(path, value, exact_type)
            if found is not None:
                return found
        found = mismatch(
            f"{prefix}.lane_selection.attempts",
            record.lane_selection.attempts,
            tuple,
        )
        if found is not None:
            return found
        found = mismatch(f"{prefix}.residuals", record.residuals, tuple)
        if found is not None:
            return found
        for path, value, exact_type in (
            (
                f"{prefix}.source_unit.source_locator",
                record.source_unit.source_locator,
                SourceLocatorRef,
            ),
            (
                f"{prefix}.manifestation.locator",
                record.manifestation.locator,
                Locator,
            ),
            (
                f"{prefix}.lane_selection.detail",
                record.lane_selection.detail,
                FrozenDict,
            ),
            (
                f"{prefix}.lane_selection.quirks_disposition",
                record.lane_selection.quirks_disposition,
                QuirksDisposition,
            ),
        ):
            found = mismatch(path, value, exact_type)
            if found is not None:
                return found
        byte_count = record.manifestation.locator.byte_count
        if byte_count is not None and type(byte_count) is not int:
            return (
                f"{prefix}.manifestation.locator.byte_count",
                "int_or_none",
                _UNEXPECTED_RUNTIME_TYPE,
            )
        byte_span = record.source_unit.source_locator.byte_span
        if byte_span is not None:
            if type(byte_span) is not tuple:
                return (
                    f"{prefix}.source_unit.source_locator.byte_span",
                    "tuple_or_none",
                    _UNEXPECTED_RUNTIME_TYPE,
                )
            if len(byte_span) != 2 or any(type(value) is not int for value in byte_span):
                return (
                    f"{prefix}.source_unit.source_locator.byte_span",
                    "pair_of_int",
                    "invalid_pair",
                )
        hints = record.manifestation.keeper_version_hints
        if hints is not None:
            found = mismatch(
                f"{prefix}.manifestation.keeper_version_hints",
                hints,
                KeeperVersionHints,
            )
            if found is not None:
                return found
        for attempt_index, attempt in enumerate(record.lane_selection.attempts):
            attempt_path = f"{prefix}.lane_selection.attempts[{attempt_index}]"
            found = mismatch(attempt_path, attempt, SourceLaneAttempt)
            if found is not None:
                return found
            found = mismatch(
                f"{attempt_path}.detail",
                attempt.detail,
                FrozenDict,
            )
            if found is not None:
                return found
        for residual_index, residual in enumerate(record.residuals):
            found = mismatch(
                f"{prefix}.residuals[{residual_index}]",
                residual,
                PromotionResidual,
            )
            if found is not None:
                return found
    for index, residual in enumerate(candidate_set.residuals):
        found = mismatch(
            f"candidate_set.residuals[{index}]",
            residual,
            PromotionResidual,
        )
        if found is not None:
            return found
    for index, residual in enumerate(candidate_set.all_residuals):
        found = mismatch(
            f"candidate_set.all_residuals[{index}]",
            residual,
            PromotionResidual,
        )
        if found is not None:
            return found

    def record_mismatch(path: str, record: CandidateRecord) -> tuple[str, str, str] | None:
        found = mismatch(f"{path}.record", record, CandidateRecord)
        if found is not None:
            return found
        candidate_found = candidate_shape_mismatch(path, record)
        if candidate_found is None:
            return None
        field_path, expected, _actual = candidate_found
        return field_path, expected, _CANDIDATE_FIELD_INVALID_ACTUAL

    for index, record in enumerate(candidate_set.candidates.accepted_items):
        found = record_mismatch(
            f"candidate_set.candidates.accepted_items[{index}]",
            record,
        )
        if found is not None:
            return found
    for index, rejected in enumerate(candidate_set.candidates.rejected_items):
        path = f"candidate_set.candidates.rejected_items[{index}]"
        found = mismatch(path, rejected, RejectedItem)
        if found is not None:
            return found
        for field_name, value, exact_type in (
            ("reason", rejected.reason, str),
            ("reason_code", rejected.reason_code, str),
            ("blocking", rejected.blocking, bool),
        ):
            found = mismatch(f"{path}.{field_name}", value, exact_type)
            if found is not None:
                return found
        if not rejected.reason.strip():
            return f"{path}.reason", "non_empty_str", "empty_str"
        found = record_mismatch(path, rejected.item)
        if found is not None:
            return found
    for index, pending in enumerate(candidate_set.candidates.pending_items):
        path = f"candidate_set.candidates.pending_items[{index}]"
        found = mismatch(path, pending, PendingItem)
        if found is not None:
            return found
        for field_name, value in (
            ("reason", pending.reason),
            ("reason_code", pending.reason_code),
            ("condition", pending.condition),
        ):
            found = mismatch(f"{path}.{field_name}", value, str)
            if found is not None:
                return found
        if not pending.reason.strip():
            return f"{path}.reason", "non_empty_str", "empty_str"
        if pending.condition not in PENDING_CONDITIONS:
            return f"{path}.condition", "registered_pending_condition", pending.condition
        found = record_mismatch(path, pending.item)
        if found is not None:
            return found
    return None


def _frozen_json_shape_mismatch(
    path: str,
    value: JsonValue,
) -> tuple[str, str, str] | None:
    """Validate the immutable JSON subset admitted at the promotion waist."""

    active: set[int] = set()
    stack: list[tuple[bool, str, JsonValue]] = [(False, path, value)]
    while stack:
        exiting, current_path, current = stack.pop()
        if exiting:
            active.remove(id(current))
            continue
        if current is None or type(current) in (str, int, float, bool):
            continue
        if type(current) not in (FrozenDict, tuple):
            return current_path, "immutable_json_value", _UNEXPECTED_RUNTIME_TYPE
        if id(current) in active:
            return current_path, "acyclic_immutable_json_value", "cycle"
        active.add(id(current))
        stack.append((True, current_path, current))
        if type(current) is FrozenDict:
            children: list[tuple[str, JsonValue]] = []
            # FrozenDict is a closed carrier, so its mapping API is the only
            # reachable item owner at this boundary.
            for key, inner in current.items():
                if type(key) is not str:
                    return f"{current_path}.key", "str", _UNEXPECTED_RUNTIME_TYPE
                children.append((f"{current_path}[{key}]", inner))
        else:
            children = [
                (f"{current_path}[{index}]", inner) for index, inner in enumerate(current)
            ]
        stack.extend((False, child_path, child) for child_path, child in reversed(children))
    return None


def _source_json_shape_mismatch(
    path: str,
    value: JsonValue,
) -> tuple[str, str, str] | None:
    """Validate the mutable JSON shape explicitly declared by SourceUnit."""

    active: set[int] = set()
    stack: list[tuple[bool, str, JsonValue]] = [(False, path, value)]
    while stack:
        exiting, current_path, current = stack.pop()
        if exiting:
            active.remove(id(current))
            continue
        if current is None or type(current) in (str, int, float, bool):
            continue
        if type(current) not in (dict, list):
            return current_path, "json_value", _UNEXPECTED_RUNTIME_TYPE
        if id(current) in active:
            return current_path, "acyclic_json_value", "cycle"
        active.add(id(current))
        stack.append((True, current_path, current))
        if type(current) is dict:
            children: list[tuple[str, JsonValue]] = []
            for key, inner in current.items():
                if type(key) is not str:
                    return f"{current_path}.key", "str", _UNEXPECTED_RUNTIME_TYPE
                children.append((f"{current_path}[{key}]", inner))
        else:
            children = [(f"{current_path}[{index}]", inner) for index, inner in enumerate(current)]
        stack.extend((False, child_path, child) for child_path, child in reversed(children))
    return None


def _source_primitive_mismatch(
    source_set: SourceWitnessSet,
) -> tuple[str, str, str] | None:
    """Check source-plane primitive contracts before any canonical method call."""

    def _exact(path: str, value: T, expected: type[T]) -> tuple[str, str, str] | None:
        if type(value) is expected:
            return None
        return path, expected.__name__, _UNEXPECTED_RUNTIME_TYPE

    def _registered_enum_member[T](
        path: str,
        value: T,
        enum_type: type[Availability] | type[LogicalKind] | type[SourceRole] | type[QuirksDisposition],
    ) -> tuple[str, str, str] | None:
        if not isinstance(value, enum_type):
            return path, f"registered_{enum_type.__name__}", "malformed_enum_member"
        raw_value = value.value
        if enum_type._value2member_map_.get(raw_value) is not value:
            return path, f"registered_{enum_type.__name__}", "unregistered_enum_member"
        return None

    exact = _exact
    registered_enum_member = _registered_enum_member

    required_strings: tuple[tuple[str, str], ...] = (
        ("source_witness_set.source_policy_fingerprint", source_set.source_policy_fingerprint),
    )
    for record_index, witness in enumerate(source_set.records):
        prefix = f"source_witness_set.records[{record_index}]"
        source_record = witness.source_record
        manifestation = witness.manifestation
        locator = manifestation.locator
        unit = witness.source_unit
        source_locator = unit.source_locator
        lane = witness.lane_selection
        required_strings += tuple(
            (f"{prefix}.{path}", value)
            for path, value in (
                ("source_record.jurisdiction", source_record.jurisdiction),
                ("source_record.keeper", source_record.keeper),
                ("source_record.logical_key", source_record.logical_key),
                ("source_record.schema", source_record.schema),
                ("manifestation.source_record_id", manifestation.source_record_id),
                ("manifestation.raw_witness_hash", manifestation.raw_witness_hash),
                ("manifestation.media_type", manifestation.media_type),
                ("manifestation.fetched_at", manifestation.fetched_at),
                ("manifestation.schema", manifestation.schema),
                ("manifestation.locator.scheme", locator.scheme),
                ("manifestation.locator.value", locator.value),
                ("source_unit.manifestation_id", unit.manifestation_id),
                ("source_unit.source_record_id", unit.source_record_id),
                ("source_unit.work_id", unit.work_id),
                ("source_unit.extraction_profile", unit.extraction_profile),
                ("source_unit.canonical_text", unit.canonical_text),
                ("source_unit.text_profile", unit.text_profile),
                ("source_unit.schema", unit.schema),
                ("source_unit.source_locator.jurisdiction", source_locator.jurisdiction),
                ("source_unit.source_locator.artifact_kind", source_locator.artifact_kind),
                ("source_unit.source_locator.source_id", source_locator.source_id),
                ("source_unit.source_locator.quote_hash", source_locator.quote_hash),
                ("source_unit.source_locator.normalization_policy", source_locator.normalization_policy),
                ("lane_selection.rule_id", lane.rule_id),
                ("lane_selection.phase", lane.phase),
                ("lane_selection.reason", lane.reason),
                ("lane_selection.selected_lane", lane.selected_lane),
                ("lane_selection.selected_locator", lane.selected_locator),
                ("lane_selection.strict_disposition", lane.strict_disposition),
            )
        )
        for attempt_index, attempt in enumerate(lane.attempts):
            required_strings += tuple(
                (f"{prefix}.lane_selection.attempts[{attempt_index}].{path}", value)
                for path, value in (
                    ("lane", attempt.lane),
                    ("locator", attempt.locator),
                    ("lane_attempt_status", attempt.lane_attempt_status),
                )
            )
            found = _frozen_json_shape_mismatch(
                f"{prefix}.lane_selection.attempts[{attempt_index}].detail",
                attempt.detail,
            )
            if found is not None:
                return found
        found = _frozen_json_shape_mismatch(f"{prefix}.lane_selection.detail", lane.detail)
        if found is not None:
            return found
        if type(lane.blocking) is not bool:
            return f"{prefix}.lane_selection.blocking", "bool", _UNEXPECTED_RUNTIME_TYPE
        if source_record.work_id_hint is not None and type(source_record.work_id_hint) is not str:
            return f"{prefix}.source_record.work_id_hint", "str_or_none", _UNEXPECTED_RUNTIME_TYPE
        if (
            manifestation.supersedes_manifestation_id is not None
            and type(manifestation.supersedes_manifestation_id) is not str
        ):
            return (
                f"{prefix}.manifestation.supersedes_manifestation_id",
                "str_or_none",
                _UNEXPECTED_RUNTIME_TYPE,
            )
        hints = manifestation.keeper_version_hints
        if hints is not None:
            for name, hint_value in (
                ("etag", hints.etag),
                ("last_modified", hints.last_modified),
                ("keeper_version_label", hints.keeper_version_label),
                ("consolidation_date", hints.consolidation_date),
            ):
                if hint_value is not None and type(hint_value) is not str:
                    return (
                        f"{prefix}.manifestation.keeper_version_hints.{name}",
                        "str_or_none",
                        _UNEXPECTED_RUNTIME_TYPE,
                    )
        if type(unit.source_role) not in (str, SourceRole):
            return f"{prefix}.source_unit.source_role", "SourceRole_or_str", _UNEXPECTED_RUNTIME_TYPE
        if type(source_record.logical_kind) not in (str, LogicalKind):
            return (
                f"{prefix}.source_record.logical_kind",
                "LogicalKind_or_str",
                _UNEXPECTED_RUNTIME_TYPE,
            )
        if type(manifestation.availability) not in (str, Availability):
            return (
                f"{prefix}.manifestation.availability",
                "Availability_or_str",
                _UNEXPECTED_RUNTIME_TYPE,
            )
        for path, value, enum_type in (
            (f"{prefix}.source_unit.source_role", unit.source_role, SourceRole),
            (
                f"{prefix}.source_record.logical_kind",
                source_record.logical_kind,
                LogicalKind,
            ),
            (
                f"{prefix}.manifestation.availability",
                manifestation.availability,
                Availability,
            ),
            (
                f"{prefix}.lane_selection.quirks_disposition",
                lane.quirks_disposition,
                QuirksDisposition,
            ),
        ):
            if type(value) is enum_type:
                found = registered_enum_member(path, value, enum_type)
                if found is not None:
                    return found
        source_role = unit.source_role.value if type(unit.source_role) is SourceRole else unit.source_role
        if source_role not in {role.value for role in SourceRole}:
            return f"{prefix}.source_unit.source_role", "registered_source_role", str(source_role)
        logical_kind = (
            source_record.logical_kind.value
            if type(source_record.logical_kind) is LogicalKind
            else source_record.logical_kind
        )
        if logical_kind not in {kind.value for kind in LogicalKind}:
            return f"{prefix}.source_record.logical_kind", "registered_logical_kind", str(logical_kind)
        availability = (
            manifestation.availability.value
            if type(manifestation.availability) is Availability
            else manifestation.availability
        )
        if availability not in {value.value for value in Availability}:
            return f"{prefix}.manifestation.availability", "registered_availability", str(availability)
        if locator.scheme not in {"farchive", "url", "file"}:
            return f"{prefix}.manifestation.locator.scheme", "registered_locator_scheme", str(locator.scheme)
        if type(unit.normalization_facts) is not tuple:
            return f"{prefix}.source_unit.normalization_facts", "tuple", _UNEXPECTED_RUNTIME_TYPE
        for fact_index, fact in enumerate(unit.normalization_facts):
            found = exact(f"{prefix}.source_unit.normalization_facts[{fact_index}]", fact, str)
            if found is not None:
                return found
        if unit.semantic_metadata is not None:
            if type(unit.semantic_metadata) is not dict:
                return f"{prefix}.source_unit.semantic_metadata", "dict_or_none", _UNEXPECTED_RUNTIME_TYPE
            found = _source_json_shape_mismatch(f"{prefix}.source_unit.semantic_metadata", unit.semantic_metadata)
            if found is not None:
                return found
    optional_empty_paths = {
        f"source_witness_set.records[{record_index}].lane_selection.selected_locator"
        for record_index in range(len(source_set.records))
    }
    optional_empty_paths.update(
        f"source_witness_set.records[{record_index}].lane_selection.attempts[{attempt_index}].locator"
        for record_index, witness in enumerate(source_set.records)
        for attempt_index in range(len(witness.lane_selection.attempts))
    )
    required_hash_paths = {
        "source_witness_set.source_policy_fingerprint",
        *(
            path
            for record_index in range(len(source_set.records))
            for path in (
                f"source_witness_set.records[{record_index}].manifestation.source_record_id",
                f"source_witness_set.records[{record_index}].manifestation.raw_witness_hash",
                f"source_witness_set.records[{record_index}].source_unit.manifestation_id",
                f"source_witness_set.records[{record_index}].source_unit.source_record_id",
                f"source_witness_set.records[{record_index}].source_unit.source_locator.quote_hash",
            )
        ),
    }
    for path, value in required_strings:
        found = exact(path, value, str)
        if found is not None:
            return found
        if path not in optional_empty_paths and not value.strip():
            return path, "non_empty_str", "empty_str"
        if path in required_hash_paths and not is_content_hash(value):
            return path, "sha256_content_hash", "invalid_hash"
    for record_index, witness in enumerate(source_set.records):
        supersedes = witness.manifestation.supersedes_manifestation_id
        if supersedes and not is_content_hash(supersedes):
            return (
                f"source_witness_set.records[{record_index}].manifestation.supersedes_manifestation_id",
                "sha256_content_hash_or_none",
                "invalid_hash",
            )
    return None


def _normalized_carrier_mismatch(path: str, value: _CarrierInstance, carrier_type: _CarrierClass) -> tuple[str, str, str] | None:
    """Reconstruct a carrier and compare every constructor field exactly."""

    init_field_names = _init_field_names_for_type(carrier_type)
    try:
        field_map = _dataclass_init_field_map(value)
        rebuilt = carrier_type(**field_map)
    # Named hostile-field boundary: constructors may touch caller-owned values
    # (including their string/iteration protocols). No such exception may cross
    # the promotion waist as an untyped failure.
    except _CARRIER_RECONSTRUCTION_FAILURES:  # lawvm-failloud: constructor failure becomes a typed first-link carrier rejection
        return path, "constructor_normalized_carrier", "constructor_rejected_input"
    rebuilt_map = _dataclass_init_field_map(rebuilt)
    for field_name in init_field_names:
        original = field_map[field_name]
        normalized = rebuilt_map[field_name]
        if type(original) is not type(normalized) or original != normalized:
            return f"{path}.{field_name}", "normalized_constructor_field", _UNEXPECTED_RUNTIME_TYPE
    return None


def _first_link_normalization_mismatch(
    source_set: SourceWitnessSet,
    candidate_set: CandidateSet,
    claim: CandidateClaim,
) -> tuple[str, str, str] | None:
    """Rebuild all normalization-owning first-link carriers from live fields."""

    for index, witness in enumerate(source_set.records):
        prefix = f"source_witness_set.records[{index}]"
        source_carriers: list[tuple[str, _CarrierInstance, _CarrierClass]] = [
            (f"{prefix}.source_record", witness.source_record, SourceRecord),
            (
                f"{prefix}.manifestation.locator",
                witness.manifestation.locator,
                Locator,
            ),
            (f"{prefix}.manifestation", witness.manifestation, SourceManifestation),
            (
                f"{prefix}.source_unit.source_locator",
                witness.source_unit.source_locator,
                SourceLocatorRef,
            ),
            (f"{prefix}.source_unit", witness.source_unit, SourceUnit),
            (f"{prefix}.lane_selection", witness.lane_selection, SourceLaneSelectionEvidence),
            (prefix, witness, SourceWitnessRecord),
        ]
        if witness.manifestation.keeper_version_hints is not None:
            source_carriers.append(
                (
                    f"{prefix}.manifestation.keeper_version_hints",
                    witness.manifestation.keeper_version_hints,
                    KeeperVersionHints,
                )
            )
        source_carriers.extend(
            (
                f"{prefix}.lane_selection.attempts[{attempt_index}]",
                attempt,
                SourceLaneAttempt,
            )
            for attempt_index, attempt in enumerate(witness.lane_selection.attempts)
        )
        for path, value, carrier_type in source_carriers:
            found = _normalized_carrier_mismatch(path, value, carrier_type)
            if found is not None:
                return found
    found = _normalized_carrier_mismatch("source_witness_set", source_set, SourceWitnessSet)
    if found is not None:
        return found
    lanes = (
        ("accepted_items", candidate_set.candidates.accepted_items),
        ("rejected_items", tuple(item.item for item in candidate_set.candidates.rejected_items)),
        ("pending_items", tuple(item.item for item in candidate_set.candidates.pending_items)),
    )
    for lane_name, records in lanes:
        for index, record in enumerate(records):
            scope_path = f"candidate_set.candidates.{lane_name}[{index}].effective_time_scope"
            found = _normalized_carrier_mismatch(
                scope_path,
                record.effective_time_scope,
                EffectiveTimeScope,
            )
            if found is not None:
                return found
            found = _normalized_carrier_mismatch(
                f"candidate_set.candidates.{lane_name}[{index}]",
                record,
                CandidateRecord,
            )
            if found is not None:
                return found
    for path, value, carrier_type in (
        (
            "candidate_claim.effective_time_scope",
            claim.effective_time_scope,
            EffectiveTimeScope,
        ),
        ("candidate_claim", claim, CandidateClaim),
    ):
        found = _normalized_carrier_mismatch(path, value, carrier_type)
        if found is not None:
            return found
    return None


def _candidate_aggregate_normalization_mismatch(
    candidate_set: CandidateSet,
) -> tuple[str, str, str] | None:
    """Rebuild candidate aggregate carriers after their live residual audit."""

    for path, value, carrier_type in (
        ("candidate_set.coverage", candidate_set.coverage, CandidateSetCoverage),
        ("candidate_set.candidates", candidate_set.candidates, FilterResult),
        ("candidate_set", candidate_set, CandidateSet),
    ):
        found = _normalized_carrier_mismatch(path, value, carrier_type)
        if found is not None:
            return found
    return None


def _first_bad_residual(
    source_set: SourceWitnessSet,
    candidate_set: CandidateSet,
) -> tuple[str, PromotionResidual] | None:
    residuals: list[tuple[str, PromotionResidual]] = []
    residuals.extend(
        (f"source_witness_set.residuals[{index}]", residual) for index, residual in enumerate(source_set.residuals)
    )
    residuals.extend(
        (f"source_witness_set.all_residuals[{index}]", residual)
        for index, residual in enumerate(source_set.all_residuals)
    )
    for record_index, record in enumerate(source_set.records):
        residuals.extend(
            (
                f"source_witness_set.records[{record_index}].residuals[{index}]",
                residual,
            )
            for index, residual in enumerate(record.residuals)
        )
    residuals.extend(
        (f"candidate_set.residuals[{index}]", residual) for index, residual in enumerate(candidate_set.residuals)
    )
    residuals.extend(
        (f"candidate_set.all_residuals[{index}]", residual)
        for index, residual in enumerate(candidate_set.all_residuals)
    )
    return next(
        ((path, residual) for path, residual in residuals if residual.residual_id != residual.recompute_id()),
        None,
    )


def _first_bad_residual_shape(
    source_set: SourceWitnessSet,
    candidate_set: CandidateSet,
) -> tuple[str, str, str] | None:
    residuals: list[tuple[str, PromotionResidual]] = []
    residuals.extend(
        (f"source_witness_set.residuals[{index}]", residual) for index, residual in enumerate(source_set.residuals)
    )
    residuals.extend(
        (f"source_witness_set.all_residuals[{index}]", residual)
        for index, residual in enumerate(source_set.all_residuals)
    )
    for record_index, record in enumerate(source_set.records):
        residuals.extend(
            (
                f"source_witness_set.records[{record_index}].residuals[{index}]",
                residual,
            )
            for index, residual in enumerate(record.residuals)
        )
    residuals.extend(
        (f"candidate_set.residuals[{index}]", residual) for index, residual in enumerate(candidate_set.residuals)
    )
    residuals.extend(
        (f"candidate_set.all_residuals[{index}]", residual)
        for index, residual in enumerate(candidate_set.all_residuals)
    )
    for path, residual in residuals:
        for field_name, value, exact_type in (
            ("code", residual.code, str),
            ("blocking", residual.blocking, bool),
            ("open", residual.open, bool),
            ("subject_id", residual.subject_id, str),
            ("detail_hash", residual.detail_hash, str),
            ("residual_id", residual.residual_id, str),
        ):
            if type(value) is not exact_type:
                return (
                    f"{path}.{field_name}",
                    exact_type.__name__,
                    type(value).__name__,
                )
    return None


def _validate_first_link_bindings_unchecked(
    dossier: PromotionDossier,
) -> FirstLinkValidationResult:
    """Recompute the first link without granting execution authority.

    This deliberately validates an inconsistent dossier after construction: the
    dossier remains a total evidence carrier, while the permit minter consumes
    this result as a fail-closed structural check. Population exhaustiveness is
    only the declared ``SourceWitnessSet.is_complete`` / ``CandidateSet.is_mintable``
    contract available at this waist; it is not an independent source-language
    enumeration proof.
    """

    if type(dossier) is not PromotionDossier:
        raise TypeError("dossier must be PromotionDossier")
    source_set = dossier.source_witness_set
    candidate_set = dossier.candidate_set
    claim = dossier.candidate_claim
    missing = tuple(
        name
        for name, carrier in (
            ("source_witness_set", source_set),
            ("candidate_set", candidate_set),
            ("candidate_claim", claim),
        )
        if carrier is None
    )
    if missing:
        return _first_link_rejection(
            PermitMintRejectionCode.MISSING_CARRIER,
            "first-link validation requires source, candidate-set, and claim carriers",
            carrier=",".join(missing),
        )
    if source_set is None or candidate_set is None or claim is None:
        raise AssertionError("first-link missing-carrier check failed to narrow carriers")
    mismatch = _first_link_graph_type_mismatch(source_set, candidate_set, claim)
    if mismatch is not None:
        path, expected_type, actual_type = mismatch
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID
            if actual_type == _CANDIDATE_FIELD_INVALID_ACTUAL
            else PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
            "promotion carrier graph must use exact registered runtime types",
            carrier=path,
            expected=expected_type,
            actual=actual_type,
        )
    source_primitive = _source_primitive_mismatch(source_set)
    if source_primitive is not None:
        path, expected_type, actual_type = source_primitive
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "source witness primitive field violates the closed promotion-waist contract",
            carrier=path,
            expected=expected_type,
            actual=actual_type,
        )
    for path, value in (
        ("candidate_set.coverage.blocker_counts", candidate_set.coverage.blocker_counts),
        ("candidate_set.coverage.detail", candidate_set.coverage.detail),
    ):
        coverage_detail = _frozen_json_shape_mismatch(path, value)
        if coverage_detail is not None:
            detail_path, expected_type, actual_type = coverage_detail
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_FIELD_INVALID,
                "candidate coverage detail violates the closed immutable JSON contract",
                carrier=detail_path,
                expected=expected_type,
                actual=actual_type,
            )
    normalization = _first_link_normalization_mismatch(source_set, candidate_set, claim)
    if normalization is not None:
        path, expected_type, actual_type = normalization
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "first-link carrier differs from reconstruction through its owning constructor",
            carrier=path,
            expected=expected_type,
            actual=actual_type,
        )
    residual_shape = _first_bad_residual_shape(source_set, candidate_set)
    if residual_shape is not None:
        path, expected_type, actual_type = residual_shape
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "promotion residual field has a non-normalized runtime shape",
            carrier=path,
            expected=expected_type,
            actual=actual_type,
        )
    bad_residual = _first_bad_residual(source_set, candidate_set)
    if bad_residual is not None:
        path, residual = bad_residual
        return _first_link_rejection(
            PermitMintRejectionCode.RESIDUAL_INTEGRITY_MISMATCH,
            "promotion residual id does not match its live canonical content",
            carrier=path,
            expected=residual.recompute_id(),
            actual=residual.residual_id,
        )
    for record_index, record in enumerate(source_set.records):
        live_record_residuals = record.recompute_residuals()
        if tuple(item.residual_id for item in record.residuals) != tuple(
            item.residual_id for item in live_record_residuals
        ):
            return _first_link_rejection(
                PermitMintRejectionCode.SOURCE_WITNESS_SET_SNAPSHOT_MISMATCH,
                "source witness record residual snapshot differs from live recomputation",
                carrier=f"source_witness_set.records[{record_index}].residuals",
                expected=",".join(item.residual_id for item in live_record_residuals),
                actual=",".join(item.residual_id for item in record.residuals),
            )
        live_leaf = record.recompute_leaf_hash()
        if record.record_leaf_hash != live_leaf:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "source witness record leaf differs from live canonical content",
                carrier=f"source_witness_set.records[{record_index}].record_leaf_hash",
                expected=live_leaf,
                actual=record.record_leaf_hash,
            )

    live_source_record_root = source_set._record_set_root()
    if source_set.source_witness_record_set_root != live_source_record_root:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "source witness record-set root differs from live record leaves",
            carrier="source_witness_set.source_witness_record_set_root",
            expected=live_source_record_root,
            actual=source_set.source_witness_record_set_root,
        )

    source_id = source_set.recompute_id()
    if source_set.source_witness_set_id != source_id:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "source witness set id does not match its live canonical content",
            carrier="source_witness_set",
            expected=source_id,
            actual=source_set.source_witness_set_id,
        )
    if dossier.source_witness_set_id != source_id:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "dossier source witness reference does not match live source content",
            carrier="source_witness_set",
            expected=source_id,
            actual=dossier.source_witness_set_id,
        )

    candidate_set_hash = candidate_set.recompute_hash()
    if candidate_set.candidate_set_hash != candidate_set_hash:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "candidate set hash does not match its live canonical content",
            carrier="candidate_set",
            expected=candidate_set_hash,
            actual=candidate_set.candidate_set_hash,
        )
    if dossier.candidate_set_id != candidate_set_hash:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "dossier candidate-set reference does not match live candidate content",
            carrier="candidate_set",
            expected=candidate_set_hash,
            actual=dossier.candidate_set_id,
        )

    claim_id = claim.recompute_id()
    if claim.candidate_claim_id != claim_id or dossier.candidate_claim_id != claim_id:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
            "candidate claim identity does not match its live content and dossier reference",
            carrier="candidate_claim",
            expected=claim_id,
            actual=f"carrier={claim.candidate_claim_id};dossier={dossier.candidate_claim_id}",
        )
    if claim.source_witness_set_id != source_id:
        return _first_link_rejection(
            PermitMintRejectionCode.CLAIM_SOURCE_SET_MISMATCH,
            "candidate claim does not bind the dossier's live source witness set",
            carrier="candidate_claim.source_witness_set_id",
            expected=source_id,
            actual=claim.source_witness_set_id,
        )
    for record_index, witness in enumerate(source_set.records):
        jurisdiction_bindings = (
            (
                "source_record.jurisdiction",
                witness.source_record.jurisdiction,
            ),
            (
                "source_unit.source_locator.jurisdiction",
                witness.source_unit.source_locator.jurisdiction,
            ),
        )
        for field_name, actual_jurisdiction in jurisdiction_bindings:
            if actual_jurisdiction != claim.jurisdiction:
                return _first_link_rejection(
                    PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                    "source witness jurisdiction differs from the candidate claim",
                    carrier=(f"source_witness_set.records[{record_index}].{field_name}"),
                    expected=claim.jurisdiction,
                    actual=actual_jurisdiction,
                )
    if claim.candidate_set_hash != candidate_set_hash:
        return _first_link_rejection(
            PermitMintRejectionCode.CLAIM_CANDIDATE_SET_MISMATCH,
            "candidate claim does not bind the dossier's live candidate set",
            carrier="candidate_claim.candidate_set_hash",
            expected=candidate_set_hash,
            actual=claim.candidate_set_hash,
        )
    live_source_residuals = source_set.recompute_all_residuals()
    if tuple(item.residual_id for item in source_set.all_residuals) != tuple(
        item.residual_id for item in live_source_residuals
    ):
        return _first_link_rejection(
            PermitMintRejectionCode.SOURCE_WITNESS_SET_SNAPSHOT_MISMATCH,
            "source witness residual snapshot differs from live recomputation",
            carrier="source_witness_set.all_residuals",
            expected=",".join(item.residual_id for item in live_source_residuals),
            actual=",".join(item.residual_id for item in source_set.all_residuals),
        )
    if not source_set.recompute_completeness():
        return _first_link_rejection(
            PermitMintRejectionCode.SOURCE_WITNESS_SET_INCOMPLETE,
            "source witness set is empty or has an open blocking residual",
            carrier="source_witness_set.is_complete",
            expected="true",
            actual="false",
        )
    unverified_source_residuals = tuple(item for item in source_set.residuals if not item.is_open_blocking)
    if unverified_source_residuals:
        return _first_link_rejection(
            PermitMintRejectionCode.UNVERIFIED_RESIDUAL_DISPOSITION,
            "source-set caller residual disposition has not been independently verified",
            carrier="source_witness_set.residuals",
            expected="independently_verified_residual_disposition",
            actual=",".join(item.residual_id for item in unverified_source_residuals),
        )

    selected_count = candidate_set.coverage.selected_candidate_ids.count(claim.candidate_id)
    if selected_count == 0:
        return _first_link_rejection(
            PermitMintRejectionCode.SELECTED_CANDIDATE_ABSENT,
            "candidate-set coverage does not select the dossier claim",
            carrier="candidate_set.coverage.selected_candidate_ids",
            expected=claim.candidate_id,
            actual=",".join(candidate_set.coverage.selected_candidate_ids),
        )
    if selected_count > 1:
        return _first_link_rejection(
            PermitMintRejectionCode.SELECTED_CANDIDATE_DUPLICATE,
            "candidate-set coverage selects the dossier claim more than once",
            carrier="candidate_set.coverage.selected_candidate_ids",
            expected="exactly_one",
            actual=str(selected_count),
        )
    if len(candidate_set.coverage.selected_candidate_ids) != 1:
        return _first_link_rejection(
            PermitMintRejectionCode.SELECTION_NOT_SINGLETON,
            "a single-claim dossier requires exactly one globally selected candidate",
            carrier="candidate_set.coverage.selected_candidate_ids",
            expected=claim.candidate_id,
            actual=",".join(candidate_set.coverage.selected_candidate_ids),
        )

    matching_records = tuple(
        record for record in candidate_set.candidates.accepted_items if record.candidate_id == claim.candidate_id
    )
    if not matching_records:
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_RECORD_ABSENT,
            "no accepted candidate record has the selected claim id",
            carrier="candidate_set.candidates.accepted_items",
            expected=claim.candidate_id,
        )
    if len(matching_records) > 1:
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_RECORD_DUPLICATE,
            "more than one accepted candidate record has the selected claim id",
            carrier="candidate_set.candidates.accepted_items",
            expected="exactly_one",
            actual=str(len(matching_records)),
        )
    record = matching_records[0]
    live_record_region = record.recompute_target_region_commitment()
    live_claim_region = claim.recompute_target_region_commitment()
    if record.target_region_commitment != live_record_region or claim.target_region_commitment != live_claim_region:
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_MATERIALITY_INTEGRITY_MISMATCH,
            "stored target-region commitment differs from live primitive recomputation",
            carrier="target_region_commitment",
            expected=f"record={live_record_region};claim={live_claim_region}",
            actual=(f"record={record.target_region_commitment};claim={claim.target_region_commitment}"),
        )
    live_record_materiality = record.recompute_operation_materiality_commitment()
    live_claim_materiality = claim.recompute_operation_materiality_commitment()
    if (
        record.operation_materiality_commitment != live_record_materiality
        or claim.operation_materiality_commitment != live_claim_materiality
    ):
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_MATERIALITY_INTEGRITY_MISMATCH,
            "stored operation materiality differs from live primitive recomputation",
            carrier="operation_materiality_commitment",
            expected=f"record={live_record_materiality};claim={live_claim_materiality}",
            actual=(f"record={record.operation_materiality_commitment};claim={claim.operation_materiality_commitment}"),
        )
    if live_record_materiality != live_claim_materiality:
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_MATERIALITY_MISMATCH,
            "selected candidate record and candidate claim differ in operation materiality",
            carrier="candidate_claim.operation_materiality_commitment",
            expected=live_record_materiality,
            actual=live_claim_materiality,
        )
    for lane_name, lane_records in (
        ("accepted_items", candidate_set.candidates.accepted_items),
        (
            "rejected_items",
            tuple(item.item for item in candidate_set.candidates.rejected_items),
        ),
        (
            "pending_items",
            tuple(item.item for item in candidate_set.candidates.pending_items),
        ),
    ):
        for record_index, lane_record in enumerate(lane_records):
            live_leaf = lane_record.recompute_leaf_hash()
            if lane_record.candidate_record_leaf_hash != live_leaf:
                return _first_link_rejection(
                    PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                    "candidate record leaf differs from live canonical content",
                    carrier=(f"candidate_set.candidates.{lane_name}[{record_index}].candidate_record_leaf_hash"),
                    expected=live_leaf,
                    actual=lane_record.candidate_record_leaf_hash,
                )
    live_candidate_residuals = candidate_set.recompute_all_residuals()
    if tuple(item.residual_id for item in candidate_set.all_residuals) != tuple(
        item.residual_id for item in live_candidate_residuals
    ):
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_SET_SNAPSHOT_MISMATCH,
            "candidate-set residual snapshot differs from live recomputation",
            carrier="candidate_set.all_residuals",
            expected=",".join(item.residual_id for item in live_candidate_residuals),
            actual=",".join(item.residual_id for item in candidate_set.all_residuals),
        )
    aggregate_normalization = _candidate_aggregate_normalization_mismatch(candidate_set)
    if aggregate_normalization is not None:
        path, expected_type, actual_type = aggregate_normalization
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "candidate aggregate differs from reconstruction through its owning constructor",
            carrier=path,
            expected=expected_type,
            actual=actual_type,
        )
    if not candidate_set.recompute_mintability():
        return _first_link_rejection(
            PermitMintRejectionCode.CANDIDATE_SET_NOT_MINTABLE,
            "candidate set is incomplete, blocked, pending, or has no accepted candidate",
            carrier="candidate_set.is_mintable",
            expected="true",
            actual="false",
        )
    dossier_residual_ids = {
        residual.recompute_id() for residual in dossier.residuals
    }
    omitted_claim_residuals = tuple(
        sorted(set(claim.residual_ids) - dossier_residual_ids)
    )
    if omitted_claim_residuals:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
            "promotion dossier omits residuals committed by the candidate claim",
            carrier="residuals",
            expected=",".join(claim.residual_ids),
            actual=",".join(sorted(dossier_residual_ids)),
        )
    if type(dossier.residual_dispositions) is not tuple:
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "residual dispositions must use the exact immutable tuple carrier",
            carrier="residual_dispositions",
            expected="tuple",
            actual=type(dossier.residual_dispositions).__name__,
        )
    disposition_residual_ids: list[str] = []
    for index, disposition in enumerate(dossier.residual_dispositions):
        if type(disposition) is not PromotionResidualDisposition:
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_RUNTIME_TYPE_MISMATCH,
                "residual disposition has the wrong registered runtime type",
                carrier=f"residual_dispositions[{index}]",
                expected="PromotionResidualDisposition",
                actual=type(disposition).__name__,
            )
        if disposition.disposition_id != disposition.recompute_id():
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_HASH_MISMATCH,
                "residual disposition id does not match its live proof binding",
                carrier=f"residual_dispositions[{index}]",
                expected=disposition.recompute_id(),
                actual=disposition.disposition_id,
            )
        matching_residuals = tuple(
            residual
            for residual in dossier.residuals
            if residual.residual_id == disposition.original_residual_id
        )
        if (
            len(matching_residuals) != 1
            or matching_residuals[0].code != disposition.residual_code
        ):
            return _first_link_rejection(
                PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                "residual disposition does not bind one exact dossier residual fact",
                carrier=f"residual_dispositions[{index}].original_residual_id",
                expected="one_matching_residual_fact",
                actual=disposition.original_residual_id,
            )
        disposition_residual_ids.append(disposition.original_residual_id)
    if len(disposition_residual_ids) != len(set(disposition_residual_ids)):
        return _first_link_rejection(
            PermitMintRejectionCode.DOSSIER_RESIDUAL_MULTIPLICITY,
            "more than one current disposition binds the same residual fact",
            carrier="residual_dispositions",
            expected="at_most_one_per_residual",
            actual=",".join(disposition_residual_ids),
        )
    downstream = _validate_downstream_promotion_bindings(dossier, claim)
    if not downstream.valid:
        return downstream
    decision = dossier.adjudication_decision
    if decision is not None:
        for carrier, dossier_heads, decision_heads in (
            (
                "dependencies",
                dossier.dependencies,
                decision.dependency_heads,
            ),
            (
                "revocation_heads",
                dossier.revocation_heads,
                decision.revocation_heads,
            ),
        ):
            if dossier_heads != decision_heads:
                return _first_link_rejection(
                    PermitMintRejectionCode.CARRIER_BINDING_MISMATCH,
                    (
                        f"dossier {carrier} differ from adjudication "
                        f"{carrier}"
                    ),
                    carrier=carrier,
                    expected=canonical_json_hash(
                        [head.to_canonical_dict() for head in decision_heads]
                    ),
                    actual=canonical_json_hash(
                        [head.to_canonical_dict() for head in dossier_heads]
                    ),
                )
    unverified_candidate_residuals = tuple(item for item in candidate_set.residuals if not item.is_open_blocking)
    if unverified_candidate_residuals:
        return _first_link_rejection(
            PermitMintRejectionCode.UNVERIFIED_RESIDUAL_DISPOSITION,
            "candidate-set caller residual disposition has not been independently verified",
            carrier="candidate_set.residuals",
            expected="independently_verified_residual_disposition",
            actual=",".join(item.residual_id for item in unverified_candidate_residuals),
        )
    return FirstLinkValidationResult(rejection_code=None)


def validate_first_link_bindings(
    dossier: PromotionDossier,
) -> FirstLinkValidationResult:
    """Total public boundary over the detailed first-link validator."""

    if type(dossier) is not PromotionDossier:
        raise TypeError("dossier must be PromotionDossier")
    # Named malformed-graph boundary: post-construction mutation can remove a
    # slot or corrupt a protocol used by the detailed validator. A typed dossier
    # graph must still produce a typed result, never leak the incidental Python
    # exception. Static diagnostics deliberately do not render the exception.
    try:
        return _validate_first_link_bindings_unchecked(dossier)
    except _CARRIER_RECONSTRUCTION_FAILURES:  # lawvm-failloud: malformed exact dossier becomes CARRIER_FIELD_INVALID
        return _first_link_rejection(
            PermitMintRejectionCode.CARRIER_FIELD_INVALID,
            "first-link carrier graph could not be structurally validated",
            carrier="first_link_carrier_graph",
            expected="complete_typed_carrier_fields",
            actual="malformed_graph",
        )


@dataclass(frozen=True, slots=True, match_args=False)
class PromotionDossier:
    """Immutable root over every required promotion carrier and dependency head.

    Construction records even an incomplete or inconsistent dossier so a verifier
    can return a typed rejection instead of dropping it.  Validity is established
    only by :func:`mint_execution_permit`.
    """

    policy_id: str
    profile_id: str
    policy_profile_fingerprint: str
    checker_id: str
    code_id: str
    authority_regime: str
    jurisdiction: str
    source_witness_set: SourceWitnessSet | None = None
    candidate_set: CandidateSet | None = None
    candidate_claim: CandidateClaim | None = None
    authorization_assessment: AuthorizationAssessment | None = None
    dry_run_transition_proof: DryRunTransitionProof | None = None
    adjudication_decision: AdjudicationDecision | None = None
    source_witness_set_id: str = ""
    candidate_set_id: str = ""
    candidate_claim_id: str = ""
    assessment_id: str = ""
    dry_run_proof_id: str = ""
    adjudication_decision_id: str = ""
    residuals: tuple[PromotionResidual, ...] = ()
    finding_ids: tuple[str, ...] = ()
    dependencies: tuple[DependencyHead, ...] = ()
    revocation_heads: tuple[DependencyHead, ...] = ()
    residual_dispositions: tuple[PromotionResidualDisposition, ...] = ()
    allowed_adjudication_statuses: tuple[AdjudicationStatus, ...] = _DEFAULT_ALLOWED_ADJUDICATION_STATUSES
    promotion_dossier_root: str = field(init=False)

    grants_execution_permit = False
    authorizes_mutation = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "policy_id",
            _normalize_required(self.policy_id, "policy_id"),
        )
        object.__setattr__(
            self,
            "profile_id",
            _normalize_required(self.profile_id, "profile_id"),
        )
        object.__setattr__(
            self,
            "checker_id",
            _normalize_required(self.checker_id, "checker_id"),
        )
        object.__setattr__(
            self,
            "code_id",
            _normalize_required(self.code_id, "code_id"),
        )
        object.__setattr__(
            self,
            "authority_regime",
            _normalize_required(self.authority_regime, "authority_regime"),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _normalize_required(self.jurisdiction, "jurisdiction"),
        )
        object.__setattr__(
            self,
            "policy_profile_fingerprint",
            _require_hash(
                self.policy_profile_fingerprint,
                "policy_profile_fingerprint",
            ),
        )
        typed_carriers = (
            ("source_witness_set", self.source_witness_set, SourceWitnessSet),
            ("candidate_set", self.candidate_set, CandidateSet),
            ("candidate_claim", self.candidate_claim, CandidateClaim),
            (
                "authorization_assessment",
                self.authorization_assessment,
                AuthorizationAssessment,
            ),
            (
                "dry_run_transition_proof",
                self.dry_run_transition_proof,
                DryRunTransitionProof,
            ),
            (
                "adjudication_decision",
                self.adjudication_decision,
                AdjudicationDecision,
            ),
        )
        for field_name, carrier, carrier_type in typed_carriers:
            if carrier is not None and not isinstance(carrier, carrier_type):
                raise TypeError(f"{field_name} must be {carrier_type.__name__} or None")

        def _normalize_declared_ref(
            field_name: str,
            declared: str | None,
            carried: str,
        ) -> str | None:
            value = _normalize_optional(declared) or carried
            if value:
                value = _require_hash(value, field_name)
            return value

        object.__setattr__(
            self,
            "source_witness_set_id",
            _normalize_declared_ref(
                "source_witness_set_id",
                self.source_witness_set_id,
                self.source_witness_set.source_witness_set_id
                if self.source_witness_set is not None
                else "",
            ),
        )
        object.__setattr__(
            self,
            "candidate_set_id",
            _normalize_declared_ref(
                "candidate_set_id",
                self.candidate_set_id,
                self.candidate_set.candidate_set_hash
                if self.candidate_set is not None
                else "",
            ),
        )
        object.__setattr__(
            self,
            "candidate_claim_id",
            _normalize_declared_ref(
                "candidate_claim_id",
                self.candidate_claim_id,
                self.candidate_claim.candidate_claim_id
                if self.candidate_claim is not None
                else "",
            ),
        )
        object.__setattr__(
            self,
            "assessment_id",
            _normalize_declared_ref(
                "assessment_id",
                self.assessment_id,
                self.authorization_assessment.assessment_id
                if self.authorization_assessment is not None
                else "",
            ),
        )
        object.__setattr__(
            self,
            "dry_run_proof_id",
            _normalize_declared_ref(
                "dry_run_proof_id",
                self.dry_run_proof_id,
                self.dry_run_transition_proof.dry_run_proof_id
                if self.dry_run_transition_proof is not None
                else "",
            ),
        )
        object.__setattr__(
            self,
            "adjudication_decision_id",
            _normalize_declared_ref(
                "adjudication_decision_id",
                self.adjudication_decision_id,
                self.adjudication_decision.adjudication_decision_id
                if self.adjudication_decision is not None
                else "",
            ),
        )

        for index, residual in enumerate(self.residuals):
            if not isinstance(residual, PromotionResidual):
                raise TypeError(f"residuals[{index}] must be PromotionResidual")
        ordered_residuals = tuple(sorted(self.residuals, key=lambda item: item.residual_id))
        residual_ids = [item.residual_id for item in ordered_residuals]
        if len(residual_ids) != len(set(residual_ids)):
            raise ValueError("residuals contains duplicate residual_id values")
        object.__setattr__(self, "residuals", ordered_residuals)
        object.__setattr__(
            self,
            "finding_ids",
            _normalize_set(self.finding_ids, "finding_ids"),
        )
        object.__setattr__(
            self,
            "dependencies",
            _normalize_dependencies(self.dependencies, "dependencies"),
        )
        object.__setattr__(
            self,
            "revocation_heads",
            _normalize_dependencies(self.revocation_heads, "revocation_heads"),
        )
        for index, disposition in enumerate(self.residual_dispositions):
            if type(disposition) is not PromotionResidualDisposition:
                raise TypeError(
                    "residual_dispositions"
                    f"[{index}] must be PromotionResidualDisposition"
                )
        ordered_dispositions = tuple(
            sorted(
                self.residual_dispositions,
                key=lambda item: item.original_residual_id,
            )
        )
        original_ids = tuple(
            item.original_residual_id for item in ordered_dispositions
        )
        if len(original_ids) != len(set(original_ids)):
            raise ValueError(
                "residual_dispositions contains duplicate original residual ids"
            )
        object.__setattr__(
            self,
            "residual_dispositions",
            ordered_dispositions,
        )
        for index, status in enumerate(self.allowed_adjudication_statuses):
            _require_enum(
                status,
                AdjudicationStatus,
                f"allowed_adjudication_statuses[{index}]",
            )
        statuses = tuple(sorted(set(self.allowed_adjudication_statuses), key=lambda item: item.value))
        if not statuses:
            raise ValueError("allowed_adjudication_statuses must not be empty")
        object.__setattr__(self, "allowed_adjudication_statuses", statuses)
        object.__setattr__(
            self,
            "promotion_dossier_root",
            content_address(_DOMAIN_PROMOTION_DOSSIER, self._identity_body()),
        )

    def _present_carriers(self) -> tuple[str, ...]:
        pairs = (
            ("source_witness_set", self.source_witness_set),
            ("candidate_set", self.candidate_set),
            ("candidate_claim", self.candidate_claim),
            ("authorization_assessment", self.authorization_assessment),
            ("dry_run_transition_proof", self.dry_run_transition_proof),
            ("adjudication_decision", self.adjudication_decision),
        )
        return tuple(name for name, carrier in pairs if carrier is not None)

    def missing_carriers(self) -> tuple[str, ...]:
        required = (
            "source_witness_set",
            "candidate_set",
            "candidate_claim",
            "authorization_assessment",
            "dry_run_transition_proof",
            "adjudication_decision",
        )
        present = set(self._present_carriers())
        return tuple(name for name in required if name not in present)

    def _identity_body(self) -> dict[str, JsonValue]:
        present = self._present_carriers()
        missing = self.missing_carriers()
        return {
            "schema": SCHEMA_PROMOTION_DOSSIER,
            "authority_plane": "evidence",
            "grants_execution_permit": False,
            "authorizes_mutation": False,
            "carrier_schemas": {
                "source_witness_set": SCHEMA_SOURCE_WITNESS_SET,
                "candidate_set": SCHEMA_CANDIDATE_SET,
                "candidate_claim": SCHEMA_CANDIDATE_CLAIM,
                "authorization_assessment": SCHEMA_AUTHORIZATION_ASSESSMENT,
                "dry_run_transition_proof": SCHEMA_DRY_RUN_TRANSITION_PROOF,
                "adjudication_decision": SCHEMA_ADJUDICATION_DECISION,
            },
            "carrier_ids": {
                "source_witness_set_id": self.source_witness_set_id,
                "candidate_set_id": self.candidate_set_id,
                "candidate_claim_id": self.candidate_claim_id,
                "assessment_id": self.assessment_id,
                "dry_run_proof_id": self.dry_run_proof_id,
                "adjudication_decision_id": self.adjudication_decision_id,
            },
            "policy_id": self.policy_id,
            "profile_id": self.profile_id,
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "checker_id": self.checker_id,
            "code_id": self.code_id,
            "authority_regime": self.authority_regime,
            "jurisdiction": self.jurisdiction,
            "dependencies": [dependency.to_canonical_dict() for dependency in self.dependencies],
            "revocation_heads": [
                head.to_canonical_dict() for head in self.revocation_heads
            ],
            "residuals": [residual.to_canonical_dict() for residual in self.residuals],
            "residual_dispositions": [
                disposition.to_canonical_dict()
                for disposition in self.residual_dispositions
            ],
            "finding_ids": list(self.finding_ids),
            "allowed_adjudication_statuses": _enum_values(self.allowed_adjudication_statuses),
            "completeness": {
                "required_carriers": [
                    "source_witness_set",
                    "candidate_set",
                    "candidate_claim",
                    "authorization_assessment",
                    "dry_run_transition_proof",
                    "adjudication_decision",
                ],
                "present_carriers": list(present),
                "missing_carriers": list(missing),
                "complete": not missing,
            },
        }

    def recompute_root(self) -> str:
        return content_address(_DOMAIN_PROMOTION_DOSSIER, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "promotion_dossier_root": self.promotion_dossier_root,
        }


_DATACLASS_INIT_FIELD_NAMES[PromotionDossier] = frozenset(
    {
        "policy_id",
        "profile_id",
        "policy_profile_fingerprint",
        "checker_id",
        "code_id",
        "authority_regime",
        "jurisdiction",
        "source_witness_set",
        "candidate_set",
        "candidate_claim",
        "authorization_assessment",
        "dry_run_transition_proof",
        "adjudication_decision",
        "source_witness_set_id",
        "candidate_set_id",
        "candidate_claim_id",
        "assessment_id",
        "dry_run_proof_id",
        "adjudication_decision_id",
        "residuals",
        "finding_ids",
        "dependencies",
        "revocation_heads",
        "residual_dispositions",
        "allowed_adjudication_statuses",
    }
)
