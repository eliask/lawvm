"""Policy assessment for entering the exact FI pilot's isolated dry run.

This seam closes only the policy-admission blocker carried by the qualified
candidate population.  It does not prove the execution-subject join, execute a
dry run, grant a permit, or authorize replay.  The policy selection is bound to
one exact qualification and candidate claim so it cannot be reused as a bearer
capability for another subject.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import ClassVar, TypeAlias

from lawvm.core.promotion_chain_carriers.evidence import AuthorizationAssessment
from lawvm.core.promotion_chain_carriers.hashing import (
    content_address,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.types import AssessmentStatus
from lawvm.finland.pilot_candidate_account import (
    FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
)
from lawvm.finland.pilot_candidate_population_qualification import (
    FI_PILOT_POLICY_ADMISSION_UNPROVED,
    FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE,
    FiPilotCandidatePopulationQualification,
    FiPilotCandidatePopulationQualificationRejection,
)
from lawvm.finland.pilot_closed_label_account import FiPilotLabelVerificationStatus
from lawvm.substrate.canonical_json import nfc

FI_PILOT_PROMOTION_POLICY_ID = "fi.pilot.source_qualified_dry_run.v1"
FI_PILOT_PROMOTION_PROFILE_ID = "fi.pilot.legal_pit.v1"
FI_PILOT_PROMOTION_POLICY_RULE_ID = (
    "fi.2000_1021.explicit_source_qualified_dry_run_admission.v1"
)

_POLICY_DOMAIN = "lawvm.fi.pilot.promotion_assessment_policy.v1"
_POLICY_SELECTION_DOMAIN = "lawvm.fi.pilot.promotion_policy_selection.v1"
_EVIDENCE_BUNDLE_DOMAIN = "lawvm.fi.pilot.authorization_assessment_evidence.v1"

_SAFE_DEFAULT = "block_without_exact_policy_and_valid_label_signature"
_STRICT_DISPOSITION = "enter_isolated_dry_run_only_if_eligible"
_PERMISSIVE_DISPOSITION = "same_as_strict_for_reliance_pilot"
_FORBIDDEN_SHORTCUTS = (
    "assessment_as_replay_authority",
    "qualification_as_execution_subject_proof",
    "signature_as_policy_authority",
)


class FiPilotAuthorizationAssessmentError(ValueError):
    """One FI pilot assessment input is malformed or contradictory."""


def _required(value: object, name: str) -> str:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or value != nfc(value)
    ):
        raise FiPilotAuthorizationAssessmentError(
            f"{name} must be exact non-empty canonical NFC text"
        )
    return value


def _hash(value: object, name: str) -> str:
    text = _required(value, name)
    if not is_content_hash(text):
        raise FiPilotAuthorizationAssessmentError(
            f"{name} must be a canonical content address"
        )
    return text


def _policy_fingerprint() -> str:
    return content_address(
        _POLICY_DOMAIN,
        {
            "rule_id": FI_PILOT_PROMOTION_POLICY_RULE_ID,
            "policy_id": FI_PILOT_PROMOTION_POLICY_ID,
            "profile_id": FI_PILOT_PROMOTION_PROFILE_ID,
            "required_qualification_status": (
                "bounded_population_and_source_crosswalk_closed_blockers_remain"
            ),
            "required_label_verification_status": (
                "signature_valid_under_supplied_policy"
            ),
            "resolved_blocker": FI_PILOT_POLICY_ADMISSION_UNPROVED,
            "preserved_blocker": (
                FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
            ),
            "strict_disposition": _STRICT_DISPOSITION,
            "permissive_disposition": _PERMISSIVE_DISPOSITION,
            "safe_default": _SAFE_DEFAULT,
            "forbidden_shortcuts": list(_FORBIDDEN_SHORTCUTS),
            "authorizes_mutation": False,
            "grants_execution_permit": False,
        },
    )


FI_PILOT_PROMOTION_POLICY_PROFILE_FINGERPRINT = _policy_fingerprint()


@dataclass(frozen=True, slots=True)
class FiPilotPromotionAssessmentPolicy:
    """Explicit non-authorizing policy selection for one qualified claim."""

    qualification_root: str
    candidate_claim_id: str
    policy_id: str = FI_PILOT_PROMOTION_POLICY_ID
    profile_id: str = FI_PILOT_PROMOTION_PROFILE_ID
    policy_profile_fingerprint: str = field(init=False)
    policy_selection_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.qualification_root, "qualification_root")
        _hash(self.candidate_claim_id, "candidate_claim_id")
        if self.policy_id != FI_PILOT_PROMOTION_POLICY_ID:
            raise FiPilotAuthorizationAssessmentError(
                "policy_id is not the registered FI pilot policy"
            )
        if self.profile_id != FI_PILOT_PROMOTION_PROFILE_ID:
            raise FiPilotAuthorizationAssessmentError(
                "profile_id is not the registered FI pilot profile"
            )
        object.__setattr__(
            self,
            "policy_profile_fingerprint",
            FI_PILOT_PROMOTION_POLICY_PROFILE_FINGERPRINT,
        )
        object.__setattr__(
            self,
            "policy_selection_root",
            self.recompute_policy_selection_root(),
        )

    def recompute_policy_selection_root(self) -> str:
        return content_address(
            _POLICY_SELECTION_DOMAIN,
            {
                "rule_id": FI_PILOT_PROMOTION_POLICY_RULE_ID,
                "policy_id": self.policy_id,
                "profile_id": self.profile_id,
                "policy_profile_fingerprint": self.policy_profile_fingerprint,
                "qualification_root": self.qualification_root,
                "candidate_claim_id": self.candidate_claim_id,
                "authorizes_mutation": False,
                "grants_execution_permit": False,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotAuthorizationAssessmentRejected:
    rejection_code: str
    diagnostic: str

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _required(self.rejection_code, "rejection_code")
        _required(self.diagnostic, "diagnostic")
        if len(self.diagnostic) > 400:
            raise FiPilotAuthorizationAssessmentError(
                "diagnostic must contain at most 400 characters"
            )


FiPilotAuthorizationAssessmentResult: TypeAlias = (
    AuthorizationAssessment | FiPilotAuthorizationAssessmentRejected
)


def _rejected(error: Exception) -> FiPilotAuthorizationAssessmentRejected:
    return FiPilotAuthorizationAssessmentRejected(
        rejection_code="fi_pilot_authorization_assessment_rejected",
        diagnostic=nfc(str(error).strip())[:400] or type(error).__name__,
    )


def _evidence_bundle_root(
    qualification: FiPilotCandidatePopulationQualification,
    policy: FiPilotPromotionAssessmentPolicy | None,
) -> str:
    return content_address(
        _EVIDENCE_BUNDLE_DOMAIN,
        {
            "qualification_root": qualification.qualification_root,
            "candidate_account_root": qualification.candidate_account_root,
            "candidate_claim_id": (
                qualification.candidate_account.selected_claim.candidate_claim_id
            ),
            "closed_label_account_root": qualification.closed_label_account_root,
            "label_verification_root": qualification.label_verification_root,
            "policy_selection_root": (
                policy.policy_selection_root if policy is not None else None
            ),
        },
    )


def assess_fi_pilot_dry_run_eligibility(
    qualification: (
        FiPilotCandidatePopulationQualification
        | FiPilotCandidatePopulationQualificationRejection
        | None
    ),
    policy: FiPilotPromotionAssessmentPolicy | None,
) -> FiPilotAuthorizationAssessmentResult:
    """Assess only whether the exact qualified claim may enter isolated dry run."""

    try:
        if type(qualification) is not FiPilotCandidatePopulationQualification:
            raise TypeError(
                "qualification must be exactly "
                "FiPilotCandidatePopulationQualification"
            )
        live_qualification = replace(qualification)
        if (
            live_qualification != qualification
            or live_qualification.qualification_root
            != qualification.qualification_root
        ):
            raise FiPilotAuthorizationAssessmentError(
                "qualification is not exact and live-reconciled"
            )
        claim = qualification.candidate_account.selected_claim
        if policy is not None:
            if type(policy) is not FiPilotPromotionAssessmentPolicy:
                raise TypeError(
                    "policy must be exactly FiPilotPromotionAssessmentPolicy or None"
                )
            live_policy = replace(policy)
            if (
                live_policy != policy
                or policy.policy_profile_fingerprint
                != FI_PILOT_PROMOTION_POLICY_PROFILE_FINGERPRINT
                or policy.policy_selection_root
                != policy.recompute_policy_selection_root()
            ):
                raise FiPilotAuthorizationAssessmentError(
                    "policy selection is not exact and live-reconciled"
                )
            if (
                policy.qualification_root != qualification.qualification_root
                or policy.candidate_claim_id != claim.candidate_claim_id
            ):
                raise FiPilotAuthorizationAssessmentError(
                    "policy selection is bound to another qualification or claim"
                )
        blocker_codes = {
            blocker.blocker_code for blocker in qualification.blockers
        }
        expected_base = {
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
            FI_PILOT_POLICY_ADMISSION_UNPROVED,
        }
        signature_valid = (
            qualification.label_verification_status
            is FiPilotLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
        )
        expected = (
            expected_base
            if signature_valid
            else expected_base | {FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE}
        )
        if blocker_codes != expected:
            raise FiPilotAuthorizationAssessmentError(
                "qualification blocker frontier is not exact"
            )

        eligible = policy is not None and signature_valid
        satisfied = [
            "candidate_population_complete",
            "source_coordinate_crosswalk_resolved",
        ]
        unsatisfied = []
        if signature_valid:
            satisfied.append("label_signature_valid_under_supplied_policy")
        else:
            unsatisfied.append(FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE)
        if policy is not None:
            satisfied.append(FI_PILOT_POLICY_ADMISSION_UNPROVED + ":resolved")
        else:
            unsatisfied.append(FI_PILOT_POLICY_ADMISSION_UNPROVED)
        return AuthorizationAssessment(
            candidate_claim_id=claim.candidate_claim_id,
            policy_id=FI_PILOT_PROMOTION_POLICY_ID,
            profile_id=FI_PILOT_PROMOTION_PROFILE_ID,
            policy_profile_fingerprint=(
                FI_PILOT_PROMOTION_POLICY_PROFILE_FINGERPRINT
            ),
            authorization_status=(
                AssessmentStatus.ELIGIBLE_FOR_DRY_RUN
                if eligible
                else AssessmentStatus.BLOCKED
            ),
            strict_disposition=_STRICT_DISPOSITION,
            permissive_disposition=_PERMISSIVE_DISPOSITION,
            safe_default=_SAFE_DEFAULT,
            evidence_bundle_root=_evidence_bundle_root(
                qualification,
                policy,
            ),
            satisfied_clauses=tuple(satisfied),
            unsatisfied_clauses=tuple(unsatisfied),
            forbidden_proof_clauses=(
                FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
            ),
            forbidden_shortcuts=_FORBIDDEN_SHORTCUTS,
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(error)


def validate_fi_pilot_authorization_assessment(
    qualification: FiPilotCandidatePopulationQualification,
    policy: FiPilotPromotionAssessmentPolicy | None,
    assessment: AuthorizationAssessment,
) -> None:
    """Recompute one assessment from its live inputs without repairing it."""

    if type(assessment) is not AuthorizationAssessment:
        raise TypeError("assessment must be exactly AuthorizationAssessment")
    expected = assess_fi_pilot_dry_run_eligibility(qualification, policy)
    if type(expected) is not AuthorizationAssessment:
        raise FiPilotAuthorizationAssessmentError(
            "live assessment inputs no longer produce an assessment"
        )
    if (
        assessment.assessment_id != assessment.recompute_id()
        or assessment != expected
    ):
        raise FiPilotAuthorizationAssessmentError(
            "assessment differs from its live qualification and policy selection"
        )


__all__ = [
    "FI_PILOT_PROMOTION_POLICY_ID",
    "FI_PILOT_PROMOTION_POLICY_PROFILE_FINGERPRINT",
    "FI_PILOT_PROMOTION_POLICY_RULE_ID",
    "FI_PILOT_PROMOTION_PROFILE_ID",
    "FiPilotAuthorizationAssessmentRejected",
    "FiPilotAuthorizationAssessmentResult",
    "FiPilotPromotionAssessmentPolicy",
    "assess_fi_pilot_dry_run_eligibility",
    "validate_fi_pilot_authorization_assessment",
]
