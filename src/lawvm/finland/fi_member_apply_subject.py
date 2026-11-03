"""Apply-owned evidence subject for the fixed FI S2 group witness.

This adapter is intentionally narrower than the ordinary A3/A5 crosswalk.  The
S2 member/slot account supplies an expected typed operation row; the apply
boundary supplies the live resolver attempt and immediate state.  The resulting
neutral execution subject is evidence only and never authorizes or selects a
mutation.
"""

from dataclasses import dataclass
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    UnrepresentableSubjectError,
    applicability_extent_commitment,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.execution_subject_reconcile import reconcile_action_family
from lawvm.finland.fi_member_slot_scope_account import (
    FI_MEMBER_SLOT_AFFECTING_WORK_ID,
    FiMemberSlotCanonicalMember,
    FiMemberSlotScopeAccount,
    _canonical_member,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.apply_policy import FiSectionResolverAttempt

FI_MEMBER_SLOT_APPLY_SUBJECT_RULE_ID = "fi.s2.apply_subject_observation.v1"


@dataclass(frozen=True, slots=True)
class FiMemberSlotApplySubjectBinding:
    """One apply-owned singleton subject and its resolver account record."""

    canonical_member: FiMemberSlotCanonicalMember
    member: ExecutionSubjectMember
    subject: ExecutionSubjectDescriptor
    resolver_record: ResolverBindingAccountRecord

    authorizes_mutation = False
    replay_authorized = False

    def __post_init__(self) -> None:
        if type(self.canonical_member) is not FiMemberSlotCanonicalMember:
            raise TypeError("canonical_member must be exactly FiS2CanonicalMember")
        if type(self.member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        if type(self.subject) is not ExecutionSubjectDescriptor:
            raise TypeError("subject must be exactly ExecutionSubjectDescriptor")
        if type(self.resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError("resolver_record must be exactly ResolverBindingAccountRecord")
        if self.subject.kind is not SubjectKind.SINGLE or len(self.subject.members) != 1:
            raise ValueError("S2 apply subject must be one singleton member")
        if self.subject.members[0] != self.member:
            raise ValueError("S2 apply subject does not retain its bound member")
        if self.resolver_record.member_ordinal != self.member.member_ordinal:
            raise ValueError("S2 resolver record ordinal differs from subject member")
        if self.resolver_record.subject_leaf_hash != self.member.member_leaf_hash:
            raise ValueError("S2 resolver record is detached from subject member")
        if self.resolver_record.binding.binding_id != self.member.resolver_binding_id:
            raise ValueError("S2 resolver binding differs from subject member")


def _candidate_set_hash(account: FiMemberSlotScopeAccount, member: FiMemberSlotCanonicalMember) -> str:
    return canonical_json_hash(
        {
            "schema": FI_MEMBER_SLOT_APPLY_SUBJECT_RULE_ID,
            "record": "candidate_set",
            "s2_account_id": account.account_id,
            "canonical_member_id": member.member_id,
        }
    )


def _candidate_id(account: FiMemberSlotScopeAccount, member: FiMemberSlotCanonicalMember) -> str:
    return canonical_json_hash(
        {
            "schema": FI_MEMBER_SLOT_APPLY_SUBJECT_RULE_ID,
            "record": "candidate",
            "s2_account_id": account.account_id,
            "canonical_member_id": member.member_id,
            "operation_id": member.operation_id,
            "intrinsic_operation_id": member.intrinsic_operation_id,
        }
    )


def build_fi_member_slot_apply_subject_binding(
    *,
    account: FiMemberSlotScopeAccount,
    canonical_member: FiMemberSlotCanonicalMember,
    resolved_op: ResolvedOp,
    attempt: FiSectionResolverAttempt,
) -> FiMemberSlotApplySubjectBinding:
    """Build one exact S2 apply subject from live typed inputs.

    ``account`` is a comparison/denominator witness only.  The resolver
    ``attempt`` is produced by the live apply boundary and is the only source of
    the binding identity used by the subject.  Any mismatch fails closed.
    """

    if type(account) is not FiMemberSlotScopeAccount:
        raise TypeError("account must be exactly FiS2MemberSlotScopeAccount")
    if type(canonical_member) is not FiMemberSlotCanonicalMember:
        raise TypeError("canonical_member must be exactly FiS2CanonicalMember")
    if type(resolved_op) is not ResolvedOp:
        raise TypeError("resolved_op must be exactly ResolvedOp")
    if type(attempt) is not FiSectionResolverAttempt:
        raise TypeError("attempt must be exactly FiSectionResolverAttempt")
    if resolved_op.resolved_source_statute != FI_MEMBER_SLOT_AFFECTING_WORK_ID:
        raise ValueError("S2 apply subject received a foreign source statute")
    if resolved_op.op_id != canonical_member.operation_id:
        raise ValueError("S2 canonical member does not denote the live operation")
    if attempt.binding is None or attempt.binding.target_path is None:
        raise ValueError("S2 apply resolver attempt is not a resolved binding")
    target = resolved_op.resolved_target_address
    if target is None or tuple(target.path) != tuple(canonical_member.target.path):
        raise ValueError("S2 canonical target differs from the live resolved target")

    # Recompute the producer-owned S2 canonical row from the same ResolvedOp and
    # compare every semantic witness.  This is a parity check, not a second
    # canonical binder and it prevents operation-id-only joins from accepting a
    # swapped payload/span/rule/witness.
    recomputed = _canonical_member(
        resolved_op,
        amendment_id=FI_MEMBER_SLOT_AFFECTING_WORK_ID,
    )
    if recomputed is None or recomputed != canonical_member:
        raise ValueError("S2 canonical member is not a live recomputation of the operation")

    try:
        closed = extract_closed_executable_operation(resolved_op)
    except (TypeError, ValueError, UnrepresentableSubjectError) as error:
        raise ValueError(
            "S2 closed execution projection rejected "
            f"operation {resolved_op.op_id!r}: {error}"
        ) from error
    bundle_value = closed.get("elaboration_bundle")
    applicability = closed.get("applicability")
    if not isinstance(bundle_value, dict) or applicability is None:
        raise ValueError("S2 closed operation omitted payload or applicability")
    bundle = cast("dict[str, JsonValue]", bundle_value)
    payload_kind_value = bundle.get("payload_materiality_kind")
    if not isinstance(payload_kind_value, str):
        raise ValueError("S2 closed operation omitted payload materiality kind")
    payload_kind = PayloadMaterialityKind(payload_kind_value)
    action_family = reconcile_action_family(
        resolved_op,
        presented_projection=closed,
    )
    source = resolved_op.resolved_op_source
    if source is None:
        raise ValueError("S2 apply subject requires the typed operation source")
    target_path = tuple(target.path)
    claim = CandidateClaim(
        source_witness_set_id=account.account_id,
        candidate_set_hash=_candidate_set_hash(account, canonical_member),
        candidate=CandidateRecord(
            candidate_id=_candidate_id(account, canonical_member),
            action_family=action_family.value,
            target_address=target_path,
            target_region=tuple((f"{kind}:{label}" for kind, label in target_path)),
            payload_materiality_kind=payload_kind,
            payload_materiality_commitment=elaborated_payload_commitment(bundle),
            effective_time_scope=EffectiveTimeScope(valid_from=source.effective or "not_computed", valid_to=source.expires),
            extent_commitment=applicability_extent_commitment(applicability),
            branch_id=source.branch_id or "not_computed",
            authority_regime=source.authority_layer or "not_computed",
            jurisdiction="fi",
        ),
        parser_lineage_id=(canonical_member.parse_rule_id or "fi.s2.parser") + ":grammar_owned",
        elaborator_lineage_id="fi.s2.apply_subject_observation",
        lowerer_lineage_id="fi.s2.apply_subject_observation",
        forbidden_shortcuts=("s2_apply_subject_is_evidence_only",),
    )
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=claim,
        resolver_binding_id=attempt.binding.binding_id,
        closed_executable_operation=closed,
    )
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(member,),
    )
    resolver_record = capture_resolver_binding_account_record(
        ResolverBindingAccountRecord(
            member_ordinal=member.member_ordinal,
            subject_leaf_hash=member.member_leaf_hash,
            binding=attempt.binding,
        )
    )
    return FiMemberSlotApplySubjectBinding(
        canonical_member=canonical_member,
        member=member,
        subject=subject,
        resolver_record=resolver_record,
    )


__all__ = [
    "FI_MEMBER_SLOT_APPLY_SUBJECT_RULE_ID",
    "FiMemberSlotApplySubjectBinding",
    "build_fi_member_slot_apply_subject_binding",
]
