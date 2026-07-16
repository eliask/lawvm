"""Evidence-only assessment, dry-run, and adjudication carriers."""

from __future__ import annotations

from dataclasses import dataclass, field

from .hashing import (
    JsonValue,
    SCHEMA_ADJUDICATION_DECISION,
    SCHEMA_AUTHORIZATION_ASSESSMENT,
    SCHEMA_DRY_RUN_TRANSITION_PROOF,
    _DOMAIN_ADJUDICATION_DECISION,
    _DOMAIN_AUTHORIZATION_ASSESSMENT,
    _DOMAIN_DRY_RUN_TRANSITION_PROOF,
    _DOMAIN_PREDICTED_RECEIPT_SET,
    _normalize_optional,
    _normalize_required,
    _normalize_set,
    _require_bool,
    _require_enum,
    _require_hash,
    content_address,
)
from .types import (
    AdjudicationStatus,
    AssessmentStatus,
    DependencyHead,
    DeterminismStatus,
    DryRunStatus,
    ProofCheckStatus,
    _normalize_dependencies,
)


@dataclass(frozen=True, slots=True)
class AuthorizationAssessment:
    """Non-granting policy assessment: eligibility for dry run, never replay."""

    candidate_claim_id: str
    policy_id: str
    profile_id: str
    policy_profile_fingerprint: str
    authorization_status: AssessmentStatus
    strict_disposition: str
    permissive_disposition: str
    safe_default: str
    evidence_bundle_root: str
    satisfied_clauses: tuple[str, ...] = ()
    unsatisfied_clauses: tuple[str, ...] = ()
    forbidden_proof_clauses: tuple[str, ...] = ()
    forbidden_shortcuts: tuple[str, ...] = ()
    assessment_id: str = field(init=False)

    grants_execution_permit = False
    authorizes_mutation = False

    def __post_init__(self) -> None:
        _require_enum(
            self.authorization_status,
            AssessmentStatus,
            "authorization_status",
        )
        object.__setattr__(
            self,
            "candidate_claim_id",
            _require_hash(self.candidate_claim_id, "candidate_claim_id"),
        )
        for field_name in (
            "policy_id",
            "profile_id",
            "strict_disposition",
            "permissive_disposition",
            "safe_default",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_required(getattr(self, field_name), field_name),
            )
        object.__setattr__(
            self,
            "policy_profile_fingerprint",
            _require_hash(
                self.policy_profile_fingerprint,
                "policy_profile_fingerprint",
            ),
        )
        object.__setattr__(
            self,
            "evidence_bundle_root",
            _require_hash(self.evidence_bundle_root, "evidence_bundle_root"),
        )
        for field_name in (
            "satisfied_clauses",
            "unsatisfied_clauses",
            "forbidden_proof_clauses",
            "forbidden_shortcuts",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_set(getattr(self, field_name), field_name),
            )
        object.__setattr__(
            self,
            "assessment_id",
            content_address(_DOMAIN_AUTHORIZATION_ASSESSMENT, self._identity_body()),
        )

    @property
    def status(self) -> AssessmentStatus:
        """Compatibility view; the wire field is authorization_status."""

        return self.authorization_status

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_AUTHORIZATION_ASSESSMENT,
            "authority_plane": "evidence",
            "grants_execution_permit": False,
            "authorizes_mutation": False,
            "candidate_claim_id": self.candidate_claim_id,
            "policy_id": self.policy_id,
            "profile_id": self.profile_id,
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "authorization_status": self.authorization_status.value,
            "satisfied_clauses": list(self.satisfied_clauses),
            "unsatisfied_clauses": list(self.unsatisfied_clauses),
            "forbidden_proof_clauses": list(self.forbidden_proof_clauses),
            "strict_disposition": self.strict_disposition,
            "permissive_disposition": self.permissive_disposition,
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "evidence_bundle_root": self.evidence_bundle_root,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_AUTHORIZATION_ASSESSMENT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "assessment_id": self.assessment_id}


@dataclass(frozen=True, slots=True)
class DryRunTransitionProof:
    """Deterministic isolated transition evidence; never a committed replay."""

    candidate_claim_id: str
    assessment_id: str
    policy_id: str
    profile_id: str
    policy_profile_fingerprint: str
    before_state_root: str
    after_state_root: str
    resolver_binding: str
    candidate_resolution_proof_root: str
    predicted_write_receipt_ids: tuple[str, ...]
    observed_write_audit_root: str
    mutation_boundary_status: ProofCheckStatus
    occupancy_status: ProofCheckStatus
    conservation_status: ProofCheckStatus
    deterministic_runner_id: str
    determinism_status: DeterminismStatus
    determinism_proof_root: str
    determinism_execution_count: int
    checker_equivalent_proof: bool
    phase_status: DryRunStatus
    predicted_migration_ids: tuple[str, ...] = ()
    predicted_finding_ids: tuple[str, ...] = ()
    rejected_item_ids: tuple[str, ...] = ()
    predicted_receipt_set_root: str = field(init=False)
    dry_run_proof_id: str = field(init=False)

    commits_state = False
    grants_execution_permit = False
    authorizes_mutation = False

    def __post_init__(self) -> None:
        for value, enum_type, field_name in (
            (self.mutation_boundary_status, ProofCheckStatus, "mutation_boundary_status"),
            (self.occupancy_status, ProofCheckStatus, "occupancy_status"),
            (self.conservation_status, ProofCheckStatus, "conservation_status"),
            (self.determinism_status, DeterminismStatus, "determinism_status"),
            (self.phase_status, DryRunStatus, "phase_status"),
        ):
            _require_enum(value, enum_type, field_name)
        for field_name in (
            "candidate_claim_id",
            "assessment_id",
            "policy_profile_fingerprint",
            "before_state_root",
            "after_state_root",
            "candidate_resolution_proof_root",
            "observed_write_audit_root",
            "determinism_proof_root",
        ):
            object.__setattr__(
                self,
                field_name,
                _require_hash(getattr(self, field_name), field_name),
            )
        for field_name in (
            "policy_id",
            "profile_id",
            "resolver_binding",
            "deterministic_runner_id",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_required(getattr(self, field_name), field_name),
            )
        for field_name in (
            "predicted_write_receipt_ids",
            "predicted_migration_ids",
            "predicted_finding_ids",
            "rejected_item_ids",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_set(getattr(self, field_name), field_name),
            )
        if not isinstance(self.determinism_execution_count, int) or isinstance(
            self.determinism_execution_count, bool
        ):
            raise TypeError("determinism_execution_count must be an integer")
        if self.determinism_execution_count < 0:
            raise ValueError("determinism_execution_count cannot be negative")
        object.__setattr__(
            self,
            "checker_equivalent_proof",
            _require_bool(self.checker_equivalent_proof, "checker_equivalent_proof"),
        )
        receipt_root = content_address(
            _DOMAIN_PREDICTED_RECEIPT_SET,
            list(self.predicted_write_receipt_ids),
        )
        object.__setattr__(self, "predicted_receipt_set_root", receipt_root)
        object.__setattr__(
            self,
            "dry_run_proof_id",
            content_address(_DOMAIN_DRY_RUN_TRANSITION_PROOF, self._identity_body()),
        )

    @property
    def status(self) -> DryRunStatus:
        """Compatibility view; the wire field is phase_status."""

        return self.phase_status

    def recompute_predicted_receipt_set_root(self) -> str:
        return content_address(
            _DOMAIN_PREDICTED_RECEIPT_SET,
            list(self.predicted_write_receipt_ids),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_DRY_RUN_TRANSITION_PROOF,
            "authority_plane": "evidence",
            "commits_state": False,
            "grants_execution_permit": False,
            "authorizes_mutation": False,
            "candidate_claim_id": self.candidate_claim_id,
            "assessment_id": self.assessment_id,
            "policy_id": self.policy_id,
            "profile_id": self.profile_id,
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "resolver_binding": self.resolver_binding,
            "candidate_resolution_proof_root": self.candidate_resolution_proof_root,
            "predicted_write_receipt_ids": list(self.predicted_write_receipt_ids),
            "predicted_receipt_set_root": self.predicted_receipt_set_root,
            "predicted_migration_ids": list(self.predicted_migration_ids),
            "predicted_finding_ids": list(self.predicted_finding_ids),
            "rejected_item_ids": list(self.rejected_item_ids),
            "observed_write_audit_root": self.observed_write_audit_root,
            "mutation_boundary_status": self.mutation_boundary_status.value,
            "occupancy_status": self.occupancy_status.value,
            "conservation_status": self.conservation_status.value,
            "deterministic_runner_id": self.deterministic_runner_id,
            "determinism_status": self.determinism_status.value,
            "determinism_proof_root": self.determinism_proof_root,
            "determinism_execution_count": self.determinism_execution_count,
            "checker_equivalent_proof": self.checker_equivalent_proof,
            "phase_status": self.phase_status.value,
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_DRY_RUN_TRANSITION_PROOF, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "dry_run_proof_id": self.dry_run_proof_id}


@dataclass(frozen=True, slots=True)
class AdjudicationDecision:
    """Policy-relative adjudication of a proved isolated transition."""

    candidate_claim_id: str
    dry_run_proof_id: str
    policy_id: str
    authority_regime: str
    resolution_status: AdjudicationStatus
    comparison_manifestation_ids: tuple[str, ...] = ()
    adjudicator_id: str = ""
    protocol_id: str = ""
    finding_ids: tuple[str, ...] = ()
    dependency_heads: tuple[DependencyHead, ...] = ()
    adjudication_decision_id: str = field(init=False)

    grants_execution_permit = False
    authorizes_mutation = False

    def __post_init__(self) -> None:
        _require_enum(
            self.resolution_status,
            AdjudicationStatus,
            "resolution_status",
        )
        object.__setattr__(
            self,
            "candidate_claim_id",
            _require_hash(self.candidate_claim_id, "candidate_claim_id"),
        )
        object.__setattr__(
            self,
            "dry_run_proof_id",
            _require_hash(self.dry_run_proof_id, "dry_run_proof_id"),
        )
        object.__setattr__(
            self,
            "policy_id",
            _normalize_required(self.policy_id, "policy_id"),
        )
        object.__setattr__(
            self,
            "authority_regime",
            _normalize_required(self.authority_regime, "authority_regime"),
        )
        object.__setattr__(
            self,
            "comparison_manifestation_ids",
            _normalize_set(
                self.comparison_manifestation_ids,
                "comparison_manifestation_ids",
            ),
        )
        object.__setattr__(self, "adjudicator_id", _normalize_optional(self.adjudicator_id))
        object.__setattr__(self, "protocol_id", _normalize_optional(self.protocol_id))
        object.__setattr__(
            self,
            "finding_ids",
            _normalize_set(self.finding_ids, "finding_ids"),
        )
        object.__setattr__(
            self,
            "dependency_heads",
            _normalize_dependencies(self.dependency_heads, "dependency_heads"),
        )
        object.__setattr__(
            self,
            "adjudication_decision_id",
            content_address(_DOMAIN_ADJUDICATION_DECISION, self._identity_body()),
        )

    @property
    def status(self) -> AdjudicationStatus:
        """Compatibility view; the wire field is resolution_status."""

        return self.resolution_status

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_ADJUDICATION_DECISION,
            "authority_plane": "evidence",
            "grants_execution_permit": False,
            "authorizes_mutation": False,
            "candidate_claim_id": self.candidate_claim_id,
            "dry_run_proof_id": self.dry_run_proof_id,
            "policy_id": self.policy_id,
            "authority_regime": self.authority_regime,
            "resolution_status": self.resolution_status.value,
            "comparison_manifestation_ids": list(
                self.comparison_manifestation_ids
            ),
            "adjudicator_id": self.adjudicator_id,
            "protocol_id": self.protocol_id,
            "finding_ids": list(self.finding_ids),
            "dependency_heads": [
                dependency.to_canonical_dict()
                for dependency in self.dependency_heads
            ],
        }

    def recompute_id(self) -> str:
        return content_address(_DOMAIN_ADJUDICATION_DECISION, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "adjudication_decision_id": self.adjudication_decision_id,
        }
