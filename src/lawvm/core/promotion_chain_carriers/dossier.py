"""Root-committed promotion dossier."""

from __future__ import annotations

from dataclasses import dataclass, field

from .candidate import CandidateClaim
from .candidate_set import CandidateSet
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
    content_address,
)
from .source_set import SourceWitnessSet
from .types import (
    _DEFAULT_ALLOWED_ADJUDICATION_STATUSES,
    AdjudicationStatus,
    DependencyHead,
    PromotionResidual,
    _normalize_dependencies,
)

@dataclass(frozen=True, slots=True)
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
    allowed_adjudication_statuses: tuple[AdjudicationStatus, ...] = (
        _DEFAULT_ALLOWED_ADJUDICATION_STATUSES
    )
    promotion_dossier_root: str = field(init=False)

    grants_execution_permit = False
    authorizes_mutation = False

    def __post_init__(self) -> None:
        for field_name in (
            "policy_id",
            "profile_id",
            "checker_id",
            "code_id",
            "authority_regime",
            "jurisdiction",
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

        declared_refs = (
            (
                "source_witness_set_id",
                self.source_witness_set_id,
                self.source_witness_set.source_witness_set_id
                if self.source_witness_set is not None
                else "",
            ),
            (
                "candidate_set_id",
                self.candidate_set_id,
                self.candidate_set.candidate_set_hash
                if self.candidate_set is not None
                else "",
            ),
            (
                "candidate_claim_id",
                self.candidate_claim_id,
                self.candidate_claim.candidate_claim_id
                if self.candidate_claim is not None
                else "",
            ),
            (
                "assessment_id",
                self.assessment_id,
                self.authorization_assessment.assessment_id
                if self.authorization_assessment is not None
                else "",
            ),
            (
                "dry_run_proof_id",
                self.dry_run_proof_id,
                self.dry_run_transition_proof.dry_run_proof_id
                if self.dry_run_transition_proof is not None
                else "",
            ),
            (
                "adjudication_decision_id",
                self.adjudication_decision_id,
                self.adjudication_decision.adjudication_decision_id
                if self.adjudication_decision is not None
                else "",
            ),
        )
        for field_name, declared, carried in declared_refs:
            value = _normalize_optional(declared) or carried
            if value:
                value = _require_hash(value, field_name)
            object.__setattr__(self, field_name, value)

        for index, residual in enumerate(self.residuals):
            if not isinstance(residual, PromotionResidual):
                raise TypeError(f"residuals[{index}] must be PromotionResidual")
        ordered_residuals = tuple(
            sorted(self.residuals, key=lambda item: item.residual_id)
        )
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
        for index, status in enumerate(self.allowed_adjudication_statuses):
            _require_enum(
                status,
                AdjudicationStatus,
                f"allowed_adjudication_statuses[{index}]",
            )
        statuses = tuple(
            sorted(set(self.allowed_adjudication_statuses), key=lambda item: item.value)
        )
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
            "dependencies": [
                dependency.to_canonical_dict() for dependency in self.dependencies
            ],
            "residuals": [
                residual.to_canonical_dict() for residual in self.residuals
            ],
            "finding_ids": list(self.finding_ids),
            "allowed_adjudication_statuses": _enum_values(
                self.allowed_adjudication_statuses
            ),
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
