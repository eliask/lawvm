"""FI-local D2 qualification for the pinned 2000/1021 vertical.

This joins the real production candidate account to the exact closed-label
account.  The candidate account already closes its bounded, declared
``compiler_emitted_interpretations`` population; this seam closes only the
machine-proved source-coordinate crosswalk.  The available Ed25519 result
proves, at most, validity under a caller-supplied key and no independently
ratified policy root exists yet.  The execution-subject residual identity
therefore remains open alongside a policy-admission blocker.

Scaffold lifecycle (AGENTS.md §2.6a): this is the one FI pilot qualification
seam, not a generic adjudication framework.  Bank the exact source/candidate
crosswalk and its falsifiers; stop before policy admission, dry-run proof, or
execution permit.  Replace this module when a canonical promotion qualifier
owns the same proof and explicit residual-resolution semantics.  An
independently ratified policy root is a review/replacement trigger for the
label-evidence link only; it cannot prove legal-interpretation exhaustiveness,
close execution-subject compatibility, or permit promotion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias

from lawvm.core.promotion_chain_carriers.hashing import (
    content_address,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.types import PayloadMaterialityKind
from lawvm.finland.effective_date_authority import (
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
)
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.pilot_candidate_account import (
    FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
    FiPilotCandidateAccount,
    FiPilotCandidateAccountRejection,
    FiPilotResidualOwnerPhase,
)
from lawvm.finland.pilot_closed_label_account import (
    FiPilotClosedLabelAttestation,
    FiPilotClosedLabelAccount,
    FiPilotClosedLabelAccountRejection,
    FiPilotLabelAttestationVerification,
    FiPilotLabelTrustPolicy,
    FiPilotLabelVerificationStatus,
    verify_fi_pilot_closed_label_attestation,
)

_RESOLUTION_DOMAIN = "lawvm.fi.pilot.candidate_population.resolution.v1"
_BLOCKER_DOMAIN = "lawvm.fi.pilot.candidate_population.blocker.v1"
_QUALIFICATION_DOMAIN = "lawvm.fi.pilot.candidate_population.qualification.v2"
_CROSSWALK_PROOF_DOMAIN = "lawvm.fi.pilot.source_candidate_crosswalk.v1"

FI_PILOT_SOURCE_CROSSWALK_RULE_ID = (
    "fi.2000_1021.exact_label_candidate_source_crosswalk.v1"
)
FI_PILOT_POLICY_ADMISSION_UNPROVED = (
    "fi_pilot_label_policy_admission_unproved"
)
FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE = (
    "fi_pilot_label_signature_evidence_incomplete"
)
FI_PILOT_QUALIFICATION_V2_IDENTITY_MIGRATION_POLICY = (
    "v1_qualification_was_process_local_observation_only;"
    "v2_binds_the_closed_bounded_candidate_population_and_rephased_frontier;"
    "no_known_persisted_v1_qualification_population_exists_to_crosswalk"
)


class FiPilotCandidatePopulationQualificationError(ValueError):
    """One supplied FI pilot qualification input is malformed or inconsistent."""


class FiPilotResidualResolutionStatus(StrEnum):
    RESOLVED_BY_EXACT_SOURCE_CROSSWALK = (
        "resolved_by_exact_source_crosswalk"
    )


class FiPilotCandidatePopulationQualificationStatus(StrEnum):
    BOUNDED_POPULATION_AND_SOURCE_CROSSWALK_CLOSED_BLOCKERS_REMAIN = (
        "bounded_population_and_source_crosswalk_closed_blockers_remain"
    )


def _required(value: object, name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise FiPilotCandidatePopulationQualificationError(
            f"{name} must be exact non-empty stripped text"
        )
    return value


def _hash(value: object, name: str) -> str:
    text = _required(value, name)
    if not is_content_hash(text):
        raise FiPilotCandidatePopulationQualificationError(
            f"{name} must be a canonical content address"
        )
    return text


@dataclass(frozen=True, slots=True)
class FiPilotResidualResolution:
    """One explicit resolution of an existing immutable promotion residual."""

    original_residual_id: str
    residual_code: str
    resolution_status: FiPilotResidualResolutionStatus
    resolution_rule_id: str
    proof_root: str
    resolution_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.original_residual_id, "original_residual_id")
        if self.residual_code != FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE:
            raise FiPilotCandidatePopulationQualificationError(
                "this FI-local seam resolves only the source-coordinate residual"
            )
        if (
            self.resolution_status
            is not FiPilotResidualResolutionStatus.RESOLVED_BY_EXACT_SOURCE_CROSSWALK
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "resolution_status is not the registered exact-crosswalk status"
            )
        if self.resolution_rule_id != FI_PILOT_SOURCE_CROSSWALK_RULE_ID:
            raise FiPilotCandidatePopulationQualificationError(
                "resolution_rule_id is not the pinned crosswalk rule"
            )
        _hash(self.proof_root, "proof_root")
        object.__setattr__(
            self,
            "resolution_root",
            self.recompute_resolution_root(),
        )

    def recompute_resolution_root(self) -> str:
        return content_address(
            _RESOLUTION_DOMAIN,
            {
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "effect_execution_authorization": False,
                "original_residual_id": self.original_residual_id,
                "residual_code": self.residual_code,
                "resolution_status": self.resolution_status.value,
                "resolution_rule_id": self.resolution_rule_id,
                "proof_root": self.proof_root,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotQualificationBlocker:
    """One still-open qualification requirement with its original identity."""

    blocker_code: str
    subject_root: str
    reason: str
    original_residual_id: str = ""
    blocker_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _required(self.blocker_code, "blocker_code")
        _hash(self.subject_root, "subject_root")
        _required(self.reason, "reason")
        if self.original_residual_id:
            _hash(self.original_residual_id, "original_residual_id")
        object.__setattr__(
            self,
            "blocker_root",
            self.recompute_blocker_root(),
        )

    def recompute_blocker_root(self) -> str:
        return content_address(
            _BLOCKER_DOMAIN,
            {
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "effect_execution_authorization": False,
                "blocker_code": self.blocker_code,
                "subject_root": self.subject_root,
                "reason": self.reason,
                "original_residual_id": self.original_residual_id,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotCandidatePopulationQualification:
    """Machine-clean but deliberately incomplete D2 qualification result."""

    qualification_status: FiPilotCandidatePopulationQualificationStatus
    candidate_account_root: str
    candidate_account: FiPilotCandidateAccount
    closed_label_account_root: str
    label_verification_root: str
    label_verification_status: FiPilotLabelVerificationStatus
    closed_label_account: FiPilotClosedLabelAccount
    label_verification: FiPilotLabelAttestationVerification
    trust_policy: FiPilotLabelTrustPolicy | None
    attestation: FiPilotClosedLabelAttestation | None
    accepted_candidate_id: str
    target_address: tuple[tuple[str, str], ...]
    residual_resolutions: tuple[FiPilotResidualResolution, ...]
    blockers: tuple[FiPilotQualificationBlocker, ...]
    qualification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_declared_compiler_candidate_population_complete: ClassVar[bool] = True
    proves_legal_interpretation_exhaustiveness: ClassVar[bool] = False
    grants_policy_admission: ClassVar[bool] = False
    promotion_allowed: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            self.qualification_status
            is not FiPilotCandidatePopulationQualificationStatus.BOUNDED_POPULATION_AND_SOURCE_CROSSWALK_CLOSED_BLOCKERS_REMAIN
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification_status is not the registered incomplete status"
            )
        for name in (
            "candidate_account_root",
            "closed_label_account_root",
            "label_verification_root",
        ):
            _hash(getattr(self, name), name)
        if (
            type(self.candidate_account) is not FiPilotCandidateAccount
            or not self.candidate_account.supplied_account_reconciled
            or self.candidate_account.account_root != self.candidate_account_root
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification candidate account is not exact and live-reconciled"
            )
        if type(self.label_verification_status) is not FiPilotLabelVerificationStatus:
            raise FiPilotCandidatePopulationQualificationError(
                "label_verification_status must be a registered exact status"
            )
        if (
            type(self.closed_label_account) is not FiPilotClosedLabelAccount
            or type(self.label_verification)
            is not FiPilotLabelAttestationVerification
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification requires exact live label evidence carriers"
            )
        if (
            self.trust_policy is not None
            and type(self.trust_policy) is not FiPilotLabelTrustPolicy
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "trust_policy must be None or an exact registered policy"
            )
        if (
            self.attestation is not None
            and type(self.attestation) is not FiPilotClosedLabelAttestation
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "attestation must be None or an exact registered attestation"
            )
        if (
            self.closed_label_account.account_root
            != self.closed_label_account_root
            or self.label_verification.verification_root
            != self.label_verification_root
            or self.label_verification.verification_status
            is not self.label_verification_status
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification label evidence fields are not cross-bound"
            )
        if (
            self.candidate_account.occurrence_account_root
            != self.closed_label_account.occurrence_account_root
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "candidate and label accounts bind different source occurrences"
            )
        live_verification = verify_fi_pilot_closed_label_attestation(
            self.closed_label_account,
            self.trust_policy,
            self.attestation,
        )
        if (
            type(live_verification) is not FiPilotLabelAttestationVerification
            or live_verification.verification_root
            != self.label_verification_root
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification label evidence fails live re-verification"
            )
        _required(self.accepted_candidate_id, "accepted_candidate_id")
        if self.target_address != (("section", "2"),):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification target must be exactly section:2"
            )
        if (
            type(self.residual_resolutions) is not tuple
            or len(self.residual_resolutions) != 1
            or type(self.residual_resolutions[0])
            is not FiPilotResidualResolution
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification requires exactly one typed source resolution"
            )
        if type(self.blockers) is not tuple or any(
            type(blocker) is not FiPilotQualificationBlocker
            for blocker in self.blockers
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "blockers must be an exact tuple of typed blockers"
            )
        if (
            self.residual_resolutions[0].resolution_root
            != self.residual_resolutions[0].recompute_resolution_root()
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "source resolution cached identity is stale"
            )
        if any(
            blocker.blocker_root != blocker.recompute_blocker_root()
            for blocker in self.blockers
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification blocker cached identity is stale"
            )
        blocker_codes = tuple(blocker.blocker_code for blocker in self.blockers)
        required_codes = {
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
            FI_PILOT_POLICY_ADMISSION_UNPROVED,
        }
        expected_codes = (
            required_codes
            if self.label_verification_status
            is FiPilotLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
            else required_codes | {FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE}
        )
        if set(blocker_codes) != expected_codes:
            raise FiPilotCandidatePopulationQualificationError(
                "qualification blockers differ from the exact registered frontier"
            )
        if len(blocker_codes) != len(set(blocker_codes)):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification contains duplicate blocker codes"
            )
        blocker_by_code = {
            blocker.blocker_code: blocker for blocker in self.blockers
        }
        if (
            not self.candidate_account.candidate_set.recompute_mintability()
            or self.candidate_account.candidate_set.residuals
            or self.candidate_account.candidate_set.all_residuals
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification requires the closed bounded CandidateSet"
            )
        frontier_by_code = {
            item.residual.code: item
            for item in self.candidate_account.frontier_residuals
        }
        if (
            len(frontier_by_code)
            != len(self.candidate_account.frontier_residuals)
            or set(frontier_by_code)
            != {
                FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
                FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
            }
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification rephased residual frontier is not exact"
            )
        accepted = self.candidate_account.candidate_set.candidates.accepted_items
        if (
            len(accepted) != 1
            or accepted[0].candidate_id != self.accepted_candidate_id
            or accepted[0].action_family != FiClaimActionFamily.REPLACE.value
            or accepted[0].target_address != self.target_address
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "qualification accepted candidate is not the pinned replacement"
            )
        if (
            self.residual_resolutions[0].original_residual_id
            != frontier_by_code[
                FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE
            ].residual.residual_id
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "source resolution does not own the rephased source residual"
            )
        if (
            frontier_by_code[
                FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE
            ].owner_phase
            is not FiPilotResidualOwnerPhase.SOURCE_QUALIFICATION
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "source residual is not owned by source qualification"
            )
        if self.residual_resolutions[0].proof_root != _crosswalk_proof_root(
            self.candidate_account,
            self.closed_label_account,
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "source resolution proof root is not the exact account crosswalk"
            )
        subject_frontier = frontier_by_code[
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
        ]
        subject_blocker = blocker_by_code[
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
        ]
        if (
            subject_frontier.owner_phase
            is not FiPilotResidualOwnerPhase.EXECUTION_SUBJECT_PREPARATION
            or subject_blocker.subject_root != self.candidate_account_root
            or subject_blocker.original_residual_id
            != subject_frontier.residual.residual_id
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "execution-subject blocker must preserve its rephased residual identity"
            )
        for evidence_code in (
            FI_PILOT_POLICY_ADMISSION_UNPROVED,
            FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE,
        ):
            blocker = blocker_by_code.get(evidence_code)
            if blocker is not None and (
                blocker.subject_root != self.label_verification_root
                or blocker.original_residual_id
            ):
                raise FiPilotCandidatePopulationQualificationError(
                    f"{evidence_code} must bind only the label verification root"
                )
        object.__setattr__(
            self,
            "qualification_root",
            self.recompute_qualification_root(),
        )

    def recompute_qualification_root(self) -> str:
        return content_address(
            _QUALIFICATION_DOMAIN,
            {
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "effect_execution_authorization": False,
                # Legacy v2 wire spelling: changing this key would reroot the
                # qualification and every downstream assessment/join identity.
                "proves_candidate_population_complete": True,
                "proves_legal_interpretation_exhaustiveness": False,
                "grants_policy_admission": False,
                "promotion_allowed": False,
                "identity_migration_policy": (
                    FI_PILOT_QUALIFICATION_V2_IDENTITY_MIGRATION_POLICY
                ),
                "qualification_status": self.qualification_status.value,
                "candidate_account_root": self.candidate_account_root,
                "closed_label_account_root": self.closed_label_account_root,
                "label_verification_root": self.label_verification_root,
                "label_verification_status": self.label_verification_status.value,
                "accepted_candidate_id": self.accepted_candidate_id,
                "target_address": [
                    list(component) for component in self.target_address
                ],
                "residual_resolution_roots": [
                    resolution.recompute_resolution_root()
                    for resolution in self.residual_resolutions
                ],
                "blocker_roots": [
                    blocker.recompute_blocker_root()
                    for blocker in self.blockers
                ],
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotCandidatePopulationQualificationRejection:
    rejection_code: str
    reason: str
    source_snippet: str = ""

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    promotion_allowed: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _required(self.rejection_code, "rejection_code")
        _required(self.reason, "reason")
        if type(self.source_snippet) is not str or len(self.source_snippet) > 400:
            raise FiPilotCandidatePopulationQualificationError(
                "source_snippet must be bounded exact text"
            )


FiPilotCandidatePopulationQualificationResult: TypeAlias = (
    FiPilotCandidatePopulationQualification
    | FiPilotCandidatePopulationQualificationRejection
)


def _rejection(
    rejection_code: str,
    reason: str,
    source_snippet: str = "",
) -> FiPilotCandidatePopulationQualificationRejection:
    return FiPilotCandidatePopulationQualificationRejection(
        rejection_code=rejection_code,
        reason=reason[:300],
        source_snippet=source_snippet[:400],
    )


def _crosswalk_proof_root(
    candidate: FiPilotCandidateAccount,
    label: FiPilotClosedLabelAccount,
) -> str:
    accepted_candidates = candidate.candidate_set.candidates.accepted_items
    accepted_labels = tuple(
        entry for entry in label.entries if entry.target_address
    )
    if len(accepted_candidates) != 1 or len(accepted_labels) != 1:
        raise FiPilotCandidatePopulationQualificationError(
            "crosswalk proof requires one accepted candidate and label"
        )
    primary = accepted_candidates[0]
    accepted_label = accepted_labels[0]
    return content_address(
        _CROSSWALK_PROOF_DOMAIN,
        {
            "rule_id": FI_PILOT_SOURCE_CROSSWALK_RULE_ID,
            "candidate_account_root": candidate.account_root,
            "closed_label_account_root": label.account_root,
            "occurrence_account_root": candidate.occurrence_account_root,
            "cue_account_root": label.cue_account_root,
            "accepted_candidate_id": primary.candidate_id,
            "accepted_label_entry_id": accepted_label.entry_id,
            "accepted_label_cue_id": accepted_label.cue_id,
            "source_span": accepted_label.source_span.to_canonical_dict(),
            "target_address": [
                list(component) for component in primary.target_address
            ],
        },
    )


def qualify_fi_2000_1021_candidate_population(
    candidate_result: (
        FiPilotCandidateAccount | FiPilotCandidateAccountRejection | None
    ),
    label_result: (
        FiPilotClosedLabelAccount | FiPilotClosedLabelAccountRejection | None
    ),
    verification_result: (
        FiPilotLabelAttestationVerification
        | FiPilotClosedLabelAccountRejection
        | None
    ),
    trust_policy: FiPilotLabelTrustPolicy | None,
    attestation: FiPilotClosedLabelAttestation | None,
) -> FiPilotCandidatePopulationQualificationResult:
    """Recheck the production accounts and emit an honest incomplete D2 join."""

    try:
        if type(candidate_result) is not FiPilotCandidateAccount:
            raise FiPilotCandidatePopulationQualificationError(
                "qualification requires the live candidate account"
            )
        if type(label_result) is not FiPilotClosedLabelAccount:
            raise FiPilotCandidatePopulationQualificationError(
                "qualification requires the live closed-label account"
            )
        if type(verification_result) is not FiPilotLabelAttestationVerification:
            raise FiPilotCandidatePopulationQualificationError(
                "qualification requires a typed label verification result"
            )
        candidate = candidate_result
        label = label_result
        verification = verification_result
        if not candidate.supplied_account_reconciled:
            raise FiPilotCandidatePopulationQualificationError(
                "candidate account failed live reconstruction"
            )
        if (
            label.account_root != label.recompute_account_root()
            or verification.verification_root
            != verification.recompute_verification_root()
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "label or verification cached identity is stale"
            )
        if verification.account_root != label.account_root:
            raise FiPilotCandidatePopulationQualificationError(
                "verification is bound to another label account"
            )
        if candidate.occurrence_account_root != label.occurrence_account_root:
            raise FiPilotCandidatePopulationQualificationError(
                "candidate and label accounts are bound to different source occurrences"
            )
        live_verification = verify_fi_pilot_closed_label_attestation(
            label,
            trust_policy,
            attestation,
        )
        if (
            type(live_verification) is not FiPilotLabelAttestationVerification
            or live_verification.verification_root
            != verification.verification_root
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "supplied label verification does not match live "
                "detached-signature checking"
            )

        candidate_set = candidate.candidate_set
        accepted = candidate_set.candidates.accepted_items
        if (
            len(accepted) != 1
            or candidate_set.candidates.rejected_items
            or candidate_set.candidates.pending_items
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "candidate lanes do not conserve one uniquely accepted candidate"
            )
        primary = accepted[0]
        claim = candidate.selected_claim
        if (
            primary.candidate_id != claim.candidate_id
            or primary.action_family != claim.action_family
            or primary.target_address != claim.target_address
            or primary.target_region != claim.target_region
            or primary.payload_materiality_kind
            is not claim.payload_materiality_kind
            or primary.payload_materiality_commitment
            != claim.payload_materiality_commitment
            or primary.effective_time_scope != claim.effective_time_scope
            or primary.extent_commitment != claim.extent_commitment
            or primary.branch_id != claim.branch_id
            or primary.authority_regime != claim.authority_regime
            or primary.jurisdiction != claim.jurisdiction
            or primary.expected_migration_paths
            != claim.expected_migration_paths
            or primary.expected_recovery_paths
            != claim.expected_recovery_paths
            or primary.expected_editorial_projection_paths
            != claim.expected_editorial_projection_paths
            or primary.target_region_commitment
            != claim.target_region_commitment
            or primary.operation_materiality_commitment
            != claim.operation_materiality_commitment
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "candidate record and selected claim duplicate different semantics"
            )
        if (
            primary.action_family != FiClaimActionFamily.REPLACE.value
            or primary.target_address != (("section", "2"),)
            or primary.target_region != ("section:2",)
            or primary.payload_materiality_kind
            is not PayloadMaterialityKind.PAYLOAD
            or primary.branch_id != "actual"
            or primary.authority_regime != "enacted"
            or primary.jurisdiction != "fi"
            or primary.expected_migration_paths
            or primary.expected_recovery_paths
            or primary.expected_editorial_projection_paths
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "selected candidate differs from the pinned replacement semantics"
            )
        accepted_labels = tuple(
            entry for entry in label.entries if entry.target_address
        )
        if (
            len(accepted_labels) != 1
            or accepted_labels[0].target_address != primary.target_address
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "closed label target does not map one-to-one to the candidate"
            )

        if (
            not candidate_set.recompute_mintability()
            or candidate_set.residuals
            or candidate_set.all_residuals
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "candidate population is not the exact closed bounded population"
            )
        frontier_by_code = {
            item.residual.code: item for item in candidate.frontier_residuals
        }
        expected_codes = {
            FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE,
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
        }
        if (
            len(frontier_by_code) != len(candidate.frontier_residuals)
            or set(frontier_by_code) != expected_codes
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "candidate account rephased frontier is not exact"
            )
        if candidate.temporal_authority.effective_step not in {
            "metadata",
            "separate_commencement_law",
            FI_TYPED_ENTRY_INTO_FORCE_STEP,
        }:
            raise FiPilotCandidatePopulationQualificationError(
                "candidate temporal authority is not source-qualified"
            )

        source_frontier = frontier_by_code[
            FI_PILOT_SOURCE_COORDINATE_TRACE_INCOMPLETE
        ]
        if (
            source_frontier.owner_phase
            is not FiPilotResidualOwnerPhase.SOURCE_QUALIFICATION
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "source residual has the wrong owner phase"
            )
        proof_root = _crosswalk_proof_root(candidate, label)
        resolution = FiPilotResidualResolution(
            original_residual_id=source_frontier.residual.residual_id,
            residual_code=source_frontier.residual.code,
            resolution_status=(
                FiPilotResidualResolutionStatus.RESOLVED_BY_EXACT_SOURCE_CROSSWALK
            ),
            resolution_rule_id=FI_PILOT_SOURCE_CROSSWALK_RULE_ID,
            proof_root=proof_root,
        )

        subject_frontier = frontier_by_code[
            FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
        ]
        if (
            subject_frontier.owner_phase
            is not FiPilotResidualOwnerPhase.EXECUTION_SUBJECT_PREPARATION
        ):
            raise FiPilotCandidatePopulationQualificationError(
                "execution-subject residual has the wrong owner phase"
            )
        blockers = [
            FiPilotQualificationBlocker(
                blocker_code=subject_frontier.residual.code,
                subject_root=candidate.account_root,
                original_residual_id=subject_frontier.residual.residual_id,
                reason=(
                    "execution-subject compatibility remains for the next "
                    "promotion link"
                ),
            ),
            FiPilotQualificationBlocker(
                blocker_code=FI_PILOT_POLICY_ADMISSION_UNPROVED,
                subject_root=verification.verification_root,
                reason=(
                    "no independently ratified policy root establishes the "
                    "supplied key or adjudicator identity"
                ),
            ),
        ]
        if (
            verification.verification_status
            is not FiPilotLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
        ):
            blockers.append(
                FiPilotQualificationBlocker(
                    blocker_code=FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE,
                    subject_root=verification.verification_root,
                    reason=(
                        "detached signature evidence is missing or invalid under "
                        "the supplied key descriptor"
                    ),
                )
            )
        return FiPilotCandidatePopulationQualification(
            qualification_status=(
                FiPilotCandidatePopulationQualificationStatus.BOUNDED_POPULATION_AND_SOURCE_CROSSWALK_CLOSED_BLOCKERS_REMAIN
            ),
            candidate_account_root=candidate.account_root,
            candidate_account=candidate,
            closed_label_account_root=label.account_root,
            label_verification_root=verification.verification_root,
            label_verification_status=verification.verification_status,
            closed_label_account=label,
            label_verification=verification,
            trust_policy=trust_policy,
            attestation=attestation,
            accepted_candidate_id=primary.candidate_id,
            target_address=primary.target_address,
            residual_resolutions=(resolution,),
            blockers=tuple(blockers),
        )
    except (
        FiPilotCandidatePopulationQualificationError,
        TypeError,
        ValueError,
    ) as exc:
        return _rejection(
            "fi_pilot_candidate_population_qualification_rejected",
            str(exc),
        )


__all__ = [
    "FI_PILOT_POLICY_ADMISSION_UNPROVED",
    "FI_PILOT_QUALIFICATION_V2_IDENTITY_MIGRATION_POLICY",
    "FI_PILOT_SIGNATURE_EVIDENCE_INCOMPLETE",
    "FI_PILOT_SOURCE_CROSSWALK_RULE_ID",
    "FiPilotCandidatePopulationQualification",
    "FiPilotCandidatePopulationQualificationError",
    "FiPilotCandidatePopulationQualificationRejection",
    "FiPilotCandidatePopulationQualificationResult",
    "FiPilotCandidatePopulationQualificationStatus",
    "FiPilotQualificationBlocker",
    "FiPilotResidualResolution",
    "FiPilotResidualResolutionStatus",
    "qualify_fi_2000_1021_candidate_population",
]
