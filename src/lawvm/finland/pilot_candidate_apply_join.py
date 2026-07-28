"""Post-process candidate/member join for the exact Finland pilot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar, TypeAlias, cast

from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectMember,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.finland.pilot_apply_capture import (
    FiPilotSectionApplyCaptured,
    FiPilotSectionApplyCaptureRejected,
    FiPilotSectionApplyCaptureRejectionCode,
)
from lawvm.finland.pilot_candidate_account import FiPilotCandidateAccount
from lawvm.finland.promotion_occupancy import (
    FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID,
    FiResolverLegalPathEquivalenceWitness,
    _resolver_legal_path_equivalence,
)
from lawvm.substrate.canonical_json import JsonValue, nfc


@dataclass(frozen=True, slots=True)
class FiPilotCandidateApplyJoin:
    """Candidate/member/binding join reconstructed from typed live inputs."""

    candidate_account: FiPilotCandidateAccount
    capture: FiPilotSectionApplyCaptured
    member: ExecutionSubjectMember
    resolver_record: ResolverBindingAccountRecord
    target_equivalence: FiResolverLegalPathEquivalenceWitness
    candidate_account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.candidate_account) is not FiPilotCandidateAccount
            or not self.candidate_account.supplied_account_reconciled
        ):
            raise TypeError(
                "candidate_account must be an exact live-reconciled "
                "FiPilotCandidateAccount"
            )
        expected_account_root = self.candidate_account.recompute_account_root()
        object.__setattr__(
            self,
            "candidate_account_root",
            expected_account_root,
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
    candidate_account: FiPilotCandidateAccount,
    capture: FiPilotSectionApplyCaptured,
) -> FiPilotCandidateApplyJoinResult:
    """Reconstruct the single pilot member without caller-supplied identities."""

    try:
        if type(candidate_account) is not FiPilotCandidateAccount:
            raise TypeError("candidate_account must be exactly FiPilotCandidateAccount")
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
        return FiPilotCandidateApplyJoin(
            candidate_account=candidate_account,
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
    "FiPilotCandidateApplyJoin",
    "FiPilotCandidateApplyJoinResult",
    "build_fi_pilot_candidate_apply_join",
]
