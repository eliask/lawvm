"""Repeated unpublished shadow execution for the exact Finland pilot.

This evidence-only coordinator consumes the process-private exact scheduled
operation immediately after the production fold.  It reconstructs two distinct
``ReplayState`` object graphs from the detached prefix snapshot and requires the
existing FI shadow executor to return structurally identical typed results.

AGENTS.md §2.6a lifecycle: stop at the pinned single-operation pilot and add no
public proof/authority schema; bank independently reconstructed repeatability;
replace with the independently implemented dry-run verifier; delete this
coordinator when that verifier owns the same real process input.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal, TypeAlias

from lawvm.core.compile_result import StrictProfile
from lawvm.core.filter_result import FilterResult
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.core.promotion_chain_carriers.transition_account import (
    ClosedOperationSubjectRecord,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalResolverEvidence,
    AccountLocalSubjectPopulation,
)
from lawvm.core.stage_result import CoverageCertificate
from lawvm.finland.pilot_apply_capture import (
    FiPilotSectionApplyCaptureRejected,
    FiPilotSectionApplyExecutionInput,
)
from lawvm.finland.pilot_candidate_apply_join import FiPilotCandidateApplyJoin
from lawvm.finland.promotion_shadow_batch import (
    FiPromotionShadowApplyBinding,
    FiPromotionShadowRequest,
    FiPromotionShadowResult,
    FiPromotionShadowExecuted,
    FiPromotionShadowDisposition,
    FiPromotionShadowRejected,
    run_fi_promotion_shadow_batch,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import nfc


class FiPilotRepeatedShadowRejectionCode(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    INPUT_MISMATCH = "input_mismatch"
    EXECUTION_DISAGREEMENT = "execution_disagreement"
    SHADOW_NOT_CANDIDATE = "shadow_not_candidate"


@dataclass(frozen=True, slots=True)
class FiPilotRepeatedShadowRejected:
    code: FiPilotRepeatedShadowRejectionCode
    diagnostic: str
    first_result: FiPromotionShadowResult | None = None
    second_result: FiPromotionShadowResult | None = None
    upstream_join_result: (
        FiPilotCandidateApplyJoin | FiPilotSectionApplyCaptureRejected | None
    ) = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_verification: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPilotRepeatedShadowRejectionCode:
            raise TypeError("code must be a registered repeated-shadow rejection")
        diagnostic = nfc(self.diagnostic.strip())[:400]
        if not diagnostic or diagnostic != self.diagnostic:
            raise ValueError("diagnostic must be bounded canonical NFC text")
        for result in (self.first_result, self.second_result):
            if result is not None and type(result) not in {
                FiPromotionShadowExecuted,
                FiPromotionShadowRejected,
            }:
                raise TypeError("shadow results must use the exact closed result union")
        if self.upstream_join_result is not None and type(
            self.upstream_join_result
        ) not in {
            FiPilotCandidateApplyJoin,
            FiPilotSectionApplyCaptureRejected,
        }:
            raise TypeError("upstream_join_result has the wrong exact result type")


@dataclass(frozen=True, slots=True)
class FiPilotRepeatedShadowAgreed:
    """Two equal shadow results from separately reconstructed prefix graphs."""

    first_result: FiPromotionShadowExecuted
    second_result: FiPromotionShadowExecuted
    prefix_snapshot_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    proves_successful_result_repeatability: ClassVar[bool] = True
    proves_dry_run_transition: ClassVar[bool] = False
    proves_independent_verification: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.first_result) is not FiPromotionShadowExecuted
            or type(self.second_result) is not FiPromotionShadowExecuted
        ):
            raise TypeError("agreement requires exact executed shadow results")
        if self.first_result is self.second_result:
            raise ValueError("agreement requires two distinct execution results")
        if self.first_result != self.second_result:
            raise ValueError("repeated shadow results differ")
        if (
            not is_content_hash(self.prefix_snapshot_root)
            or self.first_result.disposition
            is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
            or self.second_result.disposition
            is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
            or self.first_result.candidate_snapshot is None
            or self.second_result.candidate_snapshot is None
            or self.first_result.starting_snapshot.snapshot_root
            != self.prefix_snapshot_root
            or self.second_result.starting_snapshot.snapshot_root
            != self.prefix_snapshot_root
        ):
            raise ValueError(
                "agreement requires two complete candidates bound to the prefix root"
            )


FiPilotRepeatedShadowResult: TypeAlias = (
    FiPilotRepeatedShadowAgreed | FiPilotRepeatedShadowRejected
)


def run_fi_pilot_repeated_shadow(
    *,
    observed_input: FiPilotSectionApplyExecutionInput,
    join: FiPilotCandidateApplyJoin,
    context: StatuteContext,
    amendment_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: StrictProfile | None,
) -> FiPilotRepeatedShadowResult:
    """Run the existing shadow executor twice from distinct reconstructed roots."""

    try:
        if type(observed_input) is not FiPilotSectionApplyExecutionInput:
            raise TypeError("observed_input must be the exact process-private carrier")
        if type(join) is not FiPilotCandidateApplyJoin:
            raise TypeError("join must be exactly FiPilotCandidateApplyJoin")
        if observed_input.capture != join.capture:
            raise ValueError("candidate/apply join does not own the observed capture")
        member = join.member
        subject = ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(member,),
        )
        population = AccountLocalSubjectPopulation(
            dispositions=FilterResult(
                accepted_items=(
                    ClosedOperationSubjectRecord(
                        member_ordinal=member.member_ordinal,
                        member_leaf_hash=member.member_leaf_hash,
                        candidate_claim_id=member.candidate_claim.candidate_claim_id,
                        candidate_id=member.candidate_claim.candidate_id,
                        op_id_trace=member.operation_id,
                        resolver_binding_id=member.resolver_binding_id,
                    ),
                )
            ),
            pending_residual_mirrors=(),
            coverage=CoverageCertificate(
                unit="account_local_execution_subject_members",
                total=1,
                owned=1,
            ),
        )
        resolver_evidence = AccountLocalResolverEvidence(
            resolver_bindings=(join.resolver_record,)
        )
        binding = FiPromotionShadowApplyBinding(
            member=member,
            resolver_record=join.resolver_record,
            resolved_op=observed_input.resolved_op,
        )
        if (
            observed_input.atomic_subsection_wave_authorization_present
            or observed_input.atomic_subsection_wave_block_present
        ):
            raise ValueError(
                "the pilot shadow executor does not model atomic subsection wave inputs"
            )
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiPilotRepeatedShadowRejectionCode.INPUT_MISMATCH,
            error,
        )

    def execute_once() -> FiPromotionShadowResult:
        return run_fi_promotion_shadow_batch(
            FiPromotionShadowRequest(
                execution_subject=subject,
                occurrence_population=population,
                resolver_evidence=resolver_evidence,
                ordered_bindings=(binding,),
                starting_state=ReplayState(
                    ir=observed_input.capture.prefix_state.to_ir_node(),
                    revision=observed_input.capture.prefix_revision,
                ),
                context=context,
                amendment_id=amendment_id,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                path_hint=observed_input.path_hint,
                standalone_section_targets=(
                    observed_input.standalone_section_targets
                ),
                migration_history_seed=observed_input.migration_history_seed,
                replay_history_seed=observed_input.replay_history_seed,
            )
        )

    first = execute_once()
    second = execute_once()
    if first != second:
        return FiPilotRepeatedShadowRejected(
            code=FiPilotRepeatedShadowRejectionCode.EXECUTION_DISAGREEMENT,
            diagnostic="separately reconstructed FI pilot shadow executions differ",
            first_result=first,
            second_result=second,
        )
    if (
        type(first) is not FiPromotionShadowExecuted
        or type(second) is not FiPromotionShadowExecuted
        or first.disposition
        is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
        or second.disposition
        is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    ):
        return FiPilotRepeatedShadowRejected(
            code=FiPilotRepeatedShadowRejectionCode.SHADOW_NOT_CANDIDATE,
            diagnostic="matching shadow runs did not produce two complete candidates",
            first_result=first,
            second_result=second,
        )
    return FiPilotRepeatedShadowAgreed(
        first_result=first,
        second_result=second,
        prefix_snapshot_root=observed_input.capture.prefix_state.snapshot_root,
    )


def _rejected(
    code: FiPilotRepeatedShadowRejectionCode,
    error: Exception,
) -> FiPilotRepeatedShadowRejected:
    return FiPilotRepeatedShadowRejected(
        code=code,
        diagnostic=nfc(str(error).strip())[:400] or type(error).__name__,
    )


__all__ = [
    "FiPilotRepeatedShadowAgreed",
    "FiPilotRepeatedShadowRejected",
    "FiPilotRepeatedShadowRejectionCode",
    "FiPilotRepeatedShadowResult",
    "run_fi_pilot_repeated_shadow",
]
