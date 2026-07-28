"""Post-process candidate/member join for the exact Finland pilot."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import ClassVar, TypeAlias, cast

from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectMember,
)
from lawvm.core.promotion_chain_carriers.hashing import content_address
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.finland.pilot_apply_capture import (
    FiPilotSectionApplyCaptured,
    FiPilotSectionApplyCaptureRejected,
    FiPilotSectionApplyCaptureRejectionCode,
)
from lawvm.finland.pilot_candidate_account import (
    FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED,
    FiPilotCandidateAccount,
)
from lawvm.finland.pilot_candidate_population_qualification import (
    FiPilotCandidatePopulationQualification,
    FiPilotQualificationBlocker,
)
from lawvm.finland.promotion_occupancy import (
    FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID,
    FiResolverLegalPathEquivalenceWitness,
    _resolver_legal_path_equivalence,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes, nfc

FI_PILOT_CANDIDATE_RESOLUTION_RULE_ID = (
    "fi.2000_1021.candidate_apply_resolution_join.v1"
)
_CANDIDATE_RESOLUTION_DOMAIN = "lawvm.fi.pilot.candidate_resolution_proof.v1"


@dataclass(frozen=True, slots=True)
class FiPilotCandidateApplyJoin:
    """Candidate/member/binding join reconstructed from typed live inputs."""

    qualification: FiPilotCandidatePopulationQualification
    closed_execution_subject_blocker: FiPilotQualificationBlocker
    capture: FiPilotSectionApplyCaptured
    member: ExecutionSubjectMember
    resolver_record: ResolverBindingAccountRecord
    target_equivalence: FiResolverLegalPathEquivalenceWitness
    candidate_account_root: str = field(init=False)
    qualification_root: str = field(init=False)
    candidate_resolution_proof_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.qualification) is not FiPilotCandidatePopulationQualification:
            raise TypeError(
                "qualification must be exactly "
                "FiPilotCandidatePopulationQualification"
            )
        object.__setattr__(
            self,
            "candidate_account_root",
            self.qualification.candidate_account.recompute_account_root(),
        )
        object.__setattr__(
            self,
            "qualification_root",
            self.qualification.qualification_root,
        )
        object.__setattr__(
            self,
            "candidate_resolution_proof_root",
            self.recompute_candidate_resolution_proof_root(),
        )
        self.recompute_validation()

    @property
    def candidate_account(self) -> FiPilotCandidateAccount:
        return self.qualification.candidate_account

    def recompute_candidate_resolution_proof_root(self) -> str:
        if type(self.capture) is not FiPilotSectionApplyCaptured:
            raise TypeError("capture must be exactly FiPilotSectionApplyCaptured")
        if type(self.member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        if type(self.resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError("resolver_record must be exactly ResolverBindingAccountRecord")
        if type(self.target_equivalence) is not FiResolverLegalPathEquivalenceWitness:
            raise TypeError(
                "target_equivalence must be exactly "
                "FiResolverLegalPathEquivalenceWitness"
            )
        live_equivalence = _resolver_legal_path_equivalence(
            self.capture.binding.target_path or (),
            self.member.candidate_claim.target_address,
        )
        if live_equivalence is None or live_equivalence != self.target_equivalence:
            raise ValueError(
                "target equivalence differs from the live resolver and claim"
            )
        member_projection = cast(
            "dict[str, JsonValue]",
            self.member.to_canonical_dict(),
        )["closed_executable_operation"]
        if self.capture.prefix_state.snapshot_root != (
            self.capture.prefix_state.recompute_root()
        ):
            raise ValueError("capture prefix state cached identity is stale")
        if (
            canonical_json_bytes(member_projection).decode("utf-8")
            != self.capture.closed_operation_canonical_json
        ):
            raise ValueError(
                "member closed operation differs from the exact apply capture"
            )
        operation_identity = cast(
            "dict[str, JsonValue]",
            cast("dict[str, JsonValue]", member_projection)["operation_identity"],
        )
        if (
            operation_identity["intrinsic_operation_id"]
            != self.capture.intrinsic_operation_id
        ):
            raise ValueError(
                "capture intrinsic operation id differs from the closed operation"
            )
        live_member_leaf_hash = self.member.recompute_leaf_hash()
        if self.member.member_leaf_hash != live_member_leaf_hash:
            raise ValueError("member cached identity is stale")
        live_resolver_leaf_hash = self.resolver_record.recompute_leaf_hash()
        if (
            self.resolver_record.resolver_binding_account_leaf_hash
            != live_resolver_leaf_hash
        ):
            raise ValueError("resolver record cached identity is stale")
        if self.resolver_record.subject_leaf_hash != live_member_leaf_hash:
            raise ValueError("resolver record differs from the live candidate member")
        return content_address(
            _CANDIDATE_RESOLUTION_DOMAIN,
            {
                "rule_id": FI_PILOT_CANDIDATE_RESOLUTION_RULE_ID,
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "replay_authorized": False,
                "proves_dry_run_transition": False,
                "qualification_root": (
                    self.qualification.recompute_qualification_root()
                ),
                "candidate_account_root": (
                    self.candidate_account.recompute_account_root()
                ),
                "candidate_claim_id": (
                    self.member.candidate_claim.recompute_id()
                ),
                "closed_execution_subject_blocker_root": (
                    self.closed_execution_subject_blocker.recompute_blocker_root()
                ),
                "blocker_resolution_status": (
                    "closed_by_exact_candidate_member_resolver_join"
                ),
                "prefix_snapshot_root": self.capture.prefix_state.recompute_root(),
                "prefix_revision": self.capture.prefix_revision,
                "intrinsic_operation_id": self.capture.intrinsic_operation_id,
                "member_leaf_hash": live_member_leaf_hash,
                "resolver_binding_id": self.member.resolver_binding_id,
                "resolver_binding_account_leaf_hash": (
                    live_resolver_leaf_hash
                ),
                "target_equivalence": {
                    "rule_id": live_equivalence.rule_id,
                    "resolver_target_path": [
                        list(step)
                        for step in live_equivalence.resolver_target_path
                    ],
                    "legal_target_path": [
                        list(step) for step in live_equivalence.legal_target_path
                    ],
                    "normalized_resolver_path": [
                        list(step)
                        for step in live_equivalence.normalized_resolver_path
                    ],
                    "normalized_legal_path": [
                        list(step)
                        for step in live_equivalence.normalized_legal_path
                    ],
                    "normalization_applied": (
                        live_equivalence.normalization_applied
                    ),
                },
            },
        )

    def recompute_validation(self) -> None:
        if type(self.qualification) is not FiPilotCandidatePopulationQualification:
            raise TypeError(
                "qualification must be exactly "
                "FiPilotCandidatePopulationQualification"
            )
        live_qualification = replace(self.qualification)
        if (
            live_qualification != self.qualification
            or self.qualification.qualification_root
            != live_qualification.qualification_root
        ):
            raise ValueError(
                "qualification must be an exact live-reconciled "
                "FiPilotCandidatePopulationQualification"
            )
        candidate_account = self.qualification.candidate_account
        if (
            type(candidate_account) is not FiPilotCandidateAccount
            or not candidate_account.supplied_account_reconciled
        ):
            raise TypeError("qualification does not own a live candidate account")
        subject_blockers = tuple(
            blocker
            for blocker in self.qualification.blockers
            if blocker.blocker_code
            == FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
        )
        if (
            len(subject_blockers) != 1
            or type(self.closed_execution_subject_blocker)
            is not FiPilotQualificationBlocker
            or self.closed_execution_subject_blocker != subject_blockers[0]
            or self.closed_execution_subject_blocker.blocker_root
            != self.closed_execution_subject_blocker.recompute_blocker_root()
            or self.closed_execution_subject_blocker.subject_root
            != self.qualification.candidate_account_root
        ):
            raise ValueError(
                "join does not close the qualification's exact execution-subject blocker"
            )
        expected_account_root = self.candidate_account.recompute_account_root()
        expected_resolution_root = (
            self.recompute_candidate_resolution_proof_root()
        )
        if self.candidate_resolution_proof_root != expected_resolution_root:
            raise ValueError("candidate resolution proof root is stale")
        if (
            self.candidate_account_root != expected_account_root
            or self.qualification_root != self.qualification.qualification_root
            or self.qualification.candidate_account_root != expected_account_root
            or self.qualification.accepted_candidate_id
            != candidate_account.selected_claim.candidate_id
            or self.qualification.target_address
            != candidate_account.selected_claim.target_address
        ):
            raise ValueError(
                "qualification selection differs from its live candidate account"
            )
        if type(self.capture) is not FiPilotSectionApplyCaptured:
            raise TypeError("capture must be exactly FiPilotSectionApplyCaptured")
        if type(self.member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        if type(self.resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError("resolver_record must be exactly ResolverBindingAccountRecord")
        if type(self.target_equivalence) is not FiResolverLegalPathEquivalenceWitness:
            raise TypeError(
                "target_equivalence must be exactly "
                "FiResolverLegalPathEquivalenceWitness"
            )
        if self.member.member_ordinal != 0 or self.resolver_record.member_ordinal != 0:
            raise ValueError("the exact single-member pilot requires ordinal zero")
        if self.member.resolver_binding_id != self.capture.binding.binding_id:
            raise ValueError("member does not bind the captured resolver")
        if self.member.candidate_claim != self.candidate_account.selected_claim:
            raise ValueError("member does not bind the live candidate account claim")
        if self.resolver_record.subject_leaf_hash != self.member.member_leaf_hash:
            raise ValueError("resolver record does not bind the reconstructed member")
        recomputed_equivalence = _resolver_legal_path_equivalence(
            self.capture.binding.target_path or (),
            self.member.candidate_claim.target_address,
        )
        if (
            recomputed_equivalence is None
            or recomputed_equivalence != self.target_equivalence
            or self.target_equivalence.rule_id
            != FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID
        ):
            raise ValueError(
                "captured resolver target is not legally equivalent to the claim target"
            )
        operation = cast("dict[str, JsonValue]", self.capture.closed_operation())
        identity = cast("dict[str, JsonValue]", operation["operation_identity"])
        if self.member.operation_id != identity["op_id"]:
            raise ValueError("member operation id differs from the captured projection")


FiPilotCandidateApplyJoinResult: TypeAlias = (
    FiPilotCandidateApplyJoin | FiPilotSectionApplyCaptureRejected
)


def build_fi_pilot_candidate_apply_join(
    qualification: FiPilotCandidatePopulationQualification,
    capture: FiPilotSectionApplyCaptured,
) -> FiPilotCandidateApplyJoinResult:
    """Reconstruct the single pilot member without caller-supplied identities."""

    try:
        if type(qualification) is not FiPilotCandidatePopulationQualification:
            raise TypeError(
                "qualification must be exactly "
                "FiPilotCandidatePopulationQualification"
            )
        if (
            qualification.qualification_root
            != qualification.recompute_qualification_root()
        ):
            raise ValueError("qualification cached identity is stale")
        candidate_account = qualification.candidate_account
        if not candidate_account.supplied_account_reconciled:
            raise ValueError("candidate account is not live-reconciled")
        if type(capture) is not FiPilotSectionApplyCaptured:
            raise TypeError("capture must be exactly FiPilotSectionApplyCaptured")
        member = ExecutionSubjectMember(
            member_ordinal=0,
            candidate_claim=candidate_account.selected_claim,
            resolver_binding_id=capture.binding.binding_id,
            closed_executable_operation=capture.closed_operation(),
        )
        resolver_record = capture_resolver_binding_account_record(
            ResolverBindingAccountRecord(
                member_ordinal=0,
                subject_leaf_hash=member.member_leaf_hash,
                binding=capture.binding,
            )
        )
        if capture.binding.target_path is None:
            raise ValueError("captured resolver binding has no resolved target path")
        target_equivalence = _resolver_legal_path_equivalence(
            capture.binding.target_path,
            candidate_account.selected_claim.target_address,
        )
        if target_equivalence is None:
            raise ValueError(
                "captured resolver target is not legally equivalent to the candidate claim"
            )
        subject_blockers = tuple(
            blocker
            for blocker in qualification.blockers
            if blocker.blocker_code
            == FI_PILOT_EXECUTION_SUBJECT_COMPATIBILITY_UNPROVED
        )
        if len(subject_blockers) != 1:
            raise ValueError(
                "qualification does not carry one execution-subject blocker"
            )
        return FiPilotCandidateApplyJoin(
            qualification=qualification,
            closed_execution_subject_blocker=subject_blockers[0],
            capture=capture,
            member=member,
            resolver_record=resolver_record,
            target_equivalence=target_equivalence,
        )
    except (KeyError, TypeError, ValueError) as error:
        return FiPilotSectionApplyCaptureRejected(
            code=FiPilotSectionApplyCaptureRejectionCode.CANDIDATE_JOIN_REJECTED,
            diagnostic=nfc(str(error).strip())[:400] or type(error).__name__,
        )


__all__ = [
    "FI_PILOT_CANDIDATE_RESOLUTION_RULE_ID",
    "FiPilotCandidateApplyJoin",
    "FiPilotCandidateApplyJoinResult",
    "build_fi_pilot_candidate_apply_join",
]
