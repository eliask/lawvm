"""Independent Finland receiving checker for checked-transition history ingress.

The checker receives the actual W2A/W2B/W2C bodies, the process-owned
checkpoint expectation, and the proposed Core-neutral account in the same
process frame, and reconstructs FI-1 through FI-6 without calling the
adapter.  It calls the accepted independent W2A/W2B/W2C subcheckers only with
their results joined to the exact supplied subject.  Its agreement is Finland
receiving evidence only: Core does not import, admit, or interpret it, and it
mints no replay authority.

Relation table

| Relation | Reconstructed here from | Disagreement when |
| --- | --- | --- |
| FI-1 W2A unit to history terminal | the closed-input crosswalk, closure residuals, and the member-total W2C population (account-only projection proved empty) | a member row or residual has no terminal, a terminal has no unit, a unit is duplicated, or the staged counts do not equal the W2A/W2B totals |
| FI-2 W2A positive occurrence to W2B terminal | each relation's exact terminal species and the outer plan result | the terminal kind does not follow the relation species or the outer result |
| FI-3 produced plan member to W2C disposition | plan member order, computations, consumer dispositions | a member lacks or duplicates a disposition, the disposition species does not follow the transition species, or an outer-blocked member has a W2C row |
| FI-4 private sequence and process checkpoints | transition context, ordered outcomes, consumer result, checkpoint expectation | any endpoint or edge disagrees under the two revision domains below |
| FI-5 applied disposition to landed content | returned snapshot, canonical path, live witness native path, compiled payload, postcondition | the traversed node, detached section, payload, or afterstate root differ |
| FI-6 non-applied disposition to receipt/influence | idempotence proof (accepted subchecker), exclusion relation, unresolved terminal, influence account | a benign proof fails, an exclusion kind does not follow the relation, or an unresolved terminal lacks exactly one matching influence |

Two revision domains (never equated):

``private_pre_attempt_revision(i) = process_pre_revision + count(prior applied)``
``private_final_revision = process_pre_revision + count(all applied)``
``process_post_state_root = checked positive folded root``
``process_post_revision = process_pre_revision + 1`` when the root changed by one
aggregate installation, else ``process_pre_revision`` (blocked or no-write).

The private final revision is checked against the private computations only;
the process post pair is checked against the checkpoint expectation only.
"""

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, ClassVar, TypeVar, assert_never, final
from lawvm.finland.parser_operation_partition_check import (
    ParserOperationPartitionAgreement,
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionDisagreement,
    recheck_parser_operation_partition,
)
from lawvm.finland.op_provenance import (
    ConfidenceTier,
    RecognitionCoverage,
    RecognizerId,
    Recovered,
    RecoverySurface,
)

from lawvm.core.ir import IRNode
from lawvm.core.timeline_results import (
    TimelineParentProjectedSparseMemberEmissionRelation,
    TimelineParentMemberEmissionRelationVariant,
)
from lawvm.finland.sparse_emission_projection import (
    FiProjectedSparseMemberEmissionCapture,
    check_finland_emission_projection,
    neutral_projection_pair,
    neutral_projection_account,
    check_projection_account_copy as _check_projection_account_copy,
    original_member_capture,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineCheckedTransitionSourceAccountRoots,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCompositionConsumerDisposition,
    TimelineCompositionMemberDisposition,
    TimelineCommittedVersionInput,
    TimelineHistoryCompositionExpectedWave,
    TimelineHistoryCompositionWaveEvidence,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineHistoryInputUnitKey,
    TimelineInvalidOrUnreadableInput,
    TimelineProvedExclusionInput,
    TimelineRequiredEffectInfluence,
    TimelineRequiredEffectInfluenceAccount,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
    TimelineParentCheckedProcessTerminal,
    TimelineParentCheckedWaveCustody,
    TimelineParentCompositionProcessTerminal,
    TimelineParentCompositionReceivingInput,
    TimelineParentCompositionSourcePopulation,
    TimelineParentCompositionSourceSlot,
    TimelineParentFinalizationCustody,
    TimelineParentOrdinaryProcessTerminal,
    TimelineParentProcessEffectRails,
    TimelineParentProcessEvidenceCustody,
    TimelineParentProcessReturnCustody,
    TimelineParentProcessSharedCustody,
    TimelineParentRejectedProcessTerminal,
    TimelineParentSourceSlotIdentity,
    TimelineParentUnavailableProcessTerminal,
    TimelineParentUnresolvedProcessTerminal,
    TimelineParentZeroOutputProcessTerminal,
    is_timeline_parent_process_terminal,
    TimelineParentSelectionResidual,
    TimelineParentCompilerInputRelation,
    TimelineParentInputOccurrenceDisposition,
    TimelineParentAppliedPathState,
    TimelineParentAppliedMemberEvidence,
    TimelineParentCandidateRejection,
    TimelineParentProcessExecutionEvidence,
    TimelineParentMemberEmissionRelation,
    TimelineParentDerivativeChildSnapshotEmission,
    TimelineParentPayloadCorrespondence,
    TimelineParentUnresolvedMemberEmissionPopulation,
    TimelineParentUnresolvedMemberEmissionReason,
    ExactSectionPayloadCorrespondence,
    ExactSectionChildSnapshotCorrespondence,
    ExactSubsectionPayloadCorrespondence,
    ExactFacetPayloadCorrespondence,
    ExactItemParagraphCorrespondence,
    ExactItemParagraphRemovalCorrespondence,
    ExactSectionRepealCorrespondence,
    ExactSectionRemovalCorrespondence,
    ExactSparseTargetCompleteSubsectionCorrespondence,
    CarriedSectionHeadingCorrespondence,
    UnassignedSparseSiblingPreserveCorrespondence,
)
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlanMember,
    FinlandPlanInputOwnerKind,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    UnavailableFixedDateFact,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    verify_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.checked_transition_history_ingress import (
    FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
    FinlandParentCompositionReceivingCandidate,
    FinlandParentCompositionReceivingDisagreement,
    FinlandParentOutsideCompositionAgreement,
    FinlandParentOutsideCompositionDisagreement,
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
    FinlandParentReceivingFinding,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePopulation,
    FinlandParentSourcePlanSlot,
    FinlandParentSourceTerminalKind,
    FinlandParentSourceProcessTerminal,
    FinlandCheckedTransitionHistoryIngressInput,
    FinlandCheckedTransitionOutcomeBodies,
    FinlandPlanOccurrenceIdentity,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceOccurrence,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.exact_node_replace_seal_adapter import (
    attrs_inclusive_payload_value_root,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceIdempotenceTerminal,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_idempotence_account,
)
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
)
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionComputation,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionContradicted,
    TransitionRejected,
    TransitionUnavailable,
    TransitionWithheld,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
    ReplaceBenignHeadPreserved,
    ReplaceContradictedAttempt,
    ReplaceRejectedAttempt,
    ReplaceSuccessorInput,
    ReplaceUnavailableAttempt,
    ReplaceWithheldAttempt,
)
from lawvm.finland.structural_replace_transition_consumer_check import (
    FinlandStructuralReplaceConsumerAgreement,
    check_finland_structural_replace_consumer_result,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceFormulaOccurrenceAccount,
)
from lawvm.substrate.roots import leaf_hash

_CHECK_DOMAIN = "fi.checked_transition_history_ingress_check.v1"
_K = TimelineHistoryInputSourceTerminalKind
_ParentCopyRow = TypeVar("_ParentCopyRow")


def _require_reference_population_copy(
    *,
    original: tuple[_ParentCopyRow, ...],
    proposed: tuple[_ParentCopyRow, ...],
    path: str,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    """Join copied reference rows by identity, then check their order.

    The local indices are temporary accounting coordinates after each row has
    been uniquely joined by object reference. They are never used as identity.
    LegalOperation equality omits ``producer_occurrence_derivation``; requiring
    the original reference therefore conserves that rider too.
    """

    if type(original) is not tuple or type(proposed) is not tuple:
        findings.append(
            FinlandParentReceivingFinding(
                code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                path=f"neutral_original_copy.{path}",
                detail="original and proposed populations must remain exact tuples",
            )
        )
        return
    if len(original) != len(proposed):
        findings.append(
            FinlandParentReceivingFinding(
                code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                path=f"neutral_original_copy.{path}",
                detail="proposed population omitted or duplicated original occurrences",
            )
        )
        return

    unmatched_originals = list(range(len(original)))
    joined_original_positions: list[int] = []
    for proposed_row in proposed:
        matches = [
            original_position
            for original_position in unmatched_originals
            if original[original_position] is proposed_row
        ]
        if len(matches) != 1:
            detail = (
                "proposed occurrence has no original reference"
                if not matches
                else "proposed occurrence ambiguously matches repeated original references"
            )
            findings.append(
                FinlandParentReceivingFinding(
                    code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    path=f"neutral_original_copy.{path}",
                    detail=detail,
                )
            )
            return
        original_position = matches[0]
        unmatched_originals.remove(original_position)
        joined_original_positions.append(original_position)

    if unmatched_originals:
        findings.append(
            FinlandParentReceivingFinding(
                code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                path=f"neutral_original_copy.{path}",
                detail="original occurrences have no proposed reference copy",
            )
        )
        return
    if joined_original_positions != list(range(len(original))):
        findings.append(
            FinlandParentReceivingFinding(
                code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                path=f"neutral_original_copy.{path}",
                detail="proposed reference population changed original order",
            )
        )


def _require_hash(value: object, field_name: str) -> str:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


class FinlandCheckedTransitionHistoryIngressDisagreementCode(Enum):
    """Closed disagreement vocabulary; the code names the failed relation."""

    SPECIES = "species"
    SUBCHECK = "subcheck"
    DENOMINATOR = "denominator"
    JOIN = "join"
    CHECKPOINT = "checkpoint"
    REVISION = "revision"
    CONTENT = "content"
    INFLUENCE = "influence"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedTransitionHistoryIngressAgreement:
    """Non-authorizing Finland agreement bound to one exact account and frame."""

    history_input_account_root: str
    checkpoint_expectation_root: str
    checked_input_account_root: str
    checked_closure_root: str
    checked_plan_account_root: str
    checked_transition_root: str | None
    checked_disposition_root: str | None
    committed_version_terminal_count: int
    influence_count: int
    checked_sequence_evidence_root: str | None = None
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("history_input_account_root", self.history_input_account_root),
            ("checkpoint_expectation_root", self.checkpoint_expectation_root),
            ("checked_input_account_root", self.checked_input_account_root),
            ("checked_closure_root", self.checked_closure_root),
            ("checked_plan_account_root", self.checked_plan_account_root),
        ):
            _require_hash(value, name)
        for name, optional in (
            ("checked_transition_root", self.checked_transition_root),
            ("checked_disposition_root", self.checked_disposition_root),
            ("checked_sequence_evidence_root", self.checked_sequence_evidence_root),
        ):
            if optional is not None:
                _require_hash(optional, name)
        for name, count in (
            ("committed_version_terminal_count", self.committed_version_terminal_count),
            ("influence_count", self.influence_count),
        ):
            if type(count) is not int or count < 0:
                raise ValueError(f"{name} must be a non-negative int")
        preimage = {
            "disposition": "agreement",
            "history_input_account_root": self.history_input_account_root,
            "checkpoint_expectation_root": self.checkpoint_expectation_root,
            "checked_input_account_root": self.checked_input_account_root,
            "checked_closure_root": self.checked_closure_root,
            "checked_plan_account_root": self.checked_plan_account_root,
            "checked_transition_root": self.checked_transition_root,
            "checked_disposition_root": self.checked_disposition_root,
            "committed_version_terminal_count": self.committed_version_terminal_count,
            "influence_count": self.influence_count,
        }
        if self.checked_sequence_evidence_root is not None:
            preimage["checked_sequence_evidence_root"] = (
                self.checked_sequence_evidence_root
            )
        object.__setattr__(self, "check_root", leaf_hash(_CHECK_DOMAIN, preimage))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedTransitionHistoryIngressDisagreement:
    """Typed refusal for one relation; never a domain terminal."""

    code: FinlandCheckedTransitionHistoryIngressDisagreementCode
    path: str
    detail: str
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FinlandCheckedTransitionHistoryIngressDisagreementCode:
            raise TypeError("disagreement code must be exactly typed")
        for name, value in (("path", self.path), ("detail", self.detail)):
            if type(value) is not str or not value.strip():
                raise TypeError(f"{name} must be non-empty text")
        object.__setattr__(
            self,
            "check_root",
            leaf_hash(
                _CHECK_DOMAIN,
                {
                    "disposition": "disagreement",
                    "code": self.code.value,
                    "path": self.path,
                    "detail": self.detail[:400],
                },
            ),
        )


FinlandCheckedTransitionHistoryIngressCheckResult = (
    FinlandCheckedTransitionHistoryIngressAgreement
    | FinlandCheckedTransitionHistoryIngressDisagreement
)


class _IngressCheckFailure(ValueError):
    """Private typed failure carrying the closed code and the failing path."""

    code: FinlandCheckedTransitionHistoryIngressDisagreementCode
    path: str

    def __init__(
        self,
        code: FinlandCheckedTransitionHistoryIngressDisagreementCode,
        path: str,
        detail: str,
    ) -> None:
        self.code = code
        self.path = path
        super().__init__(detail)


def _fail(
    code: FinlandCheckedTransitionHistoryIngressDisagreementCode,
    path: str,
    detail: str,
) -> _IngressCheckFailure:
    return _IngressCheckFailure(code, path, detail)


_C = FinlandCheckedTransitionHistoryIngressDisagreementCode


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _IndexedExpectedMember:
    """One produced plan member with the index that selects its W2C outcome."""

    member_index: int
    member: FinlandActualEnactedFixedDatePlanMember


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ExpectedUnit:
    """One reconstructed expectation for exactly one history input unit."""

    stage: str
    kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    input_owner_ref: str | None
    source_member_order: int | None
    compiled_occurrence_root: str | None
    plan_member_ref: str | None
    plan_value_root: str | None
    outcome_root: str | None
    transition_check_root: str | None
    disposition_root: str | None
    idempotence_account_root: str | None
    exclusion_relation_root: str | None
    upstream_unresolved_root: str | None
    outer_result_reason: str | None
    write_region: tuple[tuple[str, str], ...] | None
    dependency_paths: tuple[str, ...] | None
    known_instant: str | None
    reason_codes: tuple[str, ...] | None
    state_revision: int | None
    member_index: int | None


_NEGATIVE_KINDS: dict[type, TimelineHistoryInputSourceTerminalKind] = {
    ReplaceRejectedAttempt: _K.REPLACE_ATTEMPT_REJECTED,
    ReplaceWithheldAttempt: _K.REPLACE_ATTEMPT_WITHHELD,
    ReplaceUnavailableAttempt: _K.REPLACE_ATTEMPT_UNAVAILABLE,
    ReplaceContradictedAttempt: _K.REPLACE_ATTEMPT_CONTRADICTED,
}
_EXPECTED_DISPOSITION_BY_RESULT: dict[type, type] = {
    TransitionApplied: ReplaceSuccessorInput,
    TransitionBenignNoWrite: ReplaceBenignHeadPreserved,
    TransitionRejected: ReplaceRejectedAttempt,
    TransitionWithheld: ReplaceWithheldAttempt,
    TransitionUnavailable: ReplaceUnavailableAttempt,
    TransitionContradicted: ReplaceContradictedAttempt,
}
_EXCLUSION_KINDS: dict[type, TimelineHistoryInputSourceTerminalKind] = {
    ExcludedHistoryDomain: _K.EXCLUDED_HISTORY_DOMAIN,
    ExcludedApplicability: _K.EXCLUDED_APPLICABILITY,
}
_CLOSURE_NEGATIVE_KINDS: dict[type, TimelineHistoryInputSourceTerminalKind] = {
    UnavailableFixedDateFact: _K.UNAVAILABLE_FIXED_DATE_FACT,
    ContradictedFixedDateFact: _K.CONTRADICTED_FIXED_DATE_FACT,
    InvalidBoundaryInput: _K.INVALID_BOUNDARY_INPUT,
}
_MEMBER_OWNER_KINDS = frozenset(
    {
        FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
        FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER,
        FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
    }
)


def _path_of(steps: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    if type(steps) is not tuple or not steps:
        raise _fail(_C.CONTENT, "path", "must be a non-empty exact path tuple")
    for index, step in enumerate(steps):
        if type(step) is not tuple or len(step) != 2:
            raise _fail(_C.CONTENT, f"path[{index}]", "must be an exact pair")
        kind, label = step
        if (
            type(kind) is not str
            or type(label) is not str
            or not kind.strip()
            or kind != kind.strip()
            or label != label.strip()
        ):
            raise _fail(
                _C.CONTENT,
                f"path[{index}]",
                "must be canonical kind/label text",
            )
    return steps


def _node_key(node: IRNode) -> tuple[str, str]:
    if type(node) is not IRNode or type(node.kind) is not IRNodeKind:
        raise _fail(_C.CONTENT, "afterstate", "contains a non-exact IRNode value")
    if node.label is None:
        return node.kind.value, ""
    if type(node.label) is not str:
        raise _fail(_C.CONTENT, "afterstate", "node label is not str or None")
    return node.kind.value, node.label


def _traverse_checked_legal_path(
    tree: IRNode,
    path: tuple[tuple[str, str], ...],
) -> IRNode:
    """Independently traverse one checked path without binding or fallback."""

    if type(tree) is not IRNode:
        raise _fail(_C.CONTENT, "afterstate", "must be exactly IRNode")
    canonical_path = _path_of(path)

    def visible_matches(node: IRNode, wanted: tuple[str, str]) -> list[IRNode]:
        matches: list[IRNode] = []
        for child in node.children:
            child_key = _node_key(child)
            if child_key == wanted:
                matches.append(child)
            elif (
                child_key[0]
                in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS
            ):
                matches.extend(visible_matches(child, wanted))
        return matches

    current = tree
    for step in canonical_path:
        matches = visible_matches(current, step)
        if len(matches) != 1:
            raise _fail(
                _C.CONTENT,
                "afterstate",
                "checked legal path must traverse to exactly one node; "
                f"step={step!r} matches={len(matches)}",
            )
        current = matches[0]
    return current


def _check_subchecks(
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    bodies: FinlandCheckedTransitionOutcomeBodies | None,
) -> None:
    """Run the accepted independent subcheckers joined to the exact subjects."""

    handoff = ingress.checked_handoff
    fresh_w2a = verify_finland_compiled_exact_section_replace(
        checked_population=handoff.account.source_population,
        product=handoff.account,
    )
    if (
        type(fresh_w2a) is not FinlandCompiledExactSectionReplaceVerificationAgreement
        or fresh_w2a != handoff.agreement
    ):
        raise _fail(_C.SUBCHECK, "checked_handoff", "W2A verifier does not agree with the carried agreement")
    plan = ingress.checked_plan
    fresh_w2b = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=plan.closed_input,
        product=plan.product,
    )
    if (
        type(fresh_w2b) is not FinlandActualEnactedFixedDatePlanVerificationAgreement
        or fresh_w2b != plan.agreement
    ):
        raise _fail(_C.SUBCHECK, "checked_plan", "W2B verifier does not agree with the carried agreement")
    binding = plan.closed_input.w2a_binding
    if (
        binding.account_root != handoff.account.account_root
        or binding.checked_population_root != handoff.agreement.checked_population_root
        or binding.successful_population_root != handoff.agreement.successful_population_root
        or binding.input_member_total != handoff.agreement.input_member_total
        or binding.positive_terminal_total != handoff.agreement.positive_terminal_total
        or binding.non_positive_terminal_total != handoff.agreement.non_positive_terminal_total
        or binding.upstream_residual_terminal_total
        != handoff.agreement.upstream_residual_terminal_total
    ):
        raise _fail(_C.JOIN, "checked_plan.closed_input.w2a_binding", "W2B binding does not join the checked W2A handoff")
    if bodies is None:
        return
    if bodies.member_effect_population != handoff.account.source_population:
        raise _fail(_C.JOIN, "transition_bodies.member_effect_population", "W2C member population is not the W2A source population")
    consumer = bodies.consumer_result
    fresh_w2c = check_finland_structural_replace_consumer_result(
        checked_population=bodies.checked_population,
        checked_plan=plan,
        checked_handoff=handoff,
        attempt_population=bodies.attempt_population,
        member_effect_population=bodies.member_effect_population,
        transition_context=bodies.transition_context,
        initial_snapshot=bodies.initial_snapshot,
        final_private_fold_snapshot=bodies.final_private_fold_snapshot,
        result=consumer,
    )
    if type(fresh_w2c) is not FinlandStructuralReplaceConsumerAgreement:
        raise _fail(_C.SUBCHECK, "transition_bodies", "W2C consumer checker does not agree")
    if type(consumer) is FinlandStructuralReplaceConsumerAccount:
        result_root = consumer.account_root
    elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
        result_root = consumer.blocked_root
    else:
        raise _fail(_C.SPECIES, "transition_bodies.consumer_result", "outside the closed union")
    if (
        fresh_w2c.result_root != result_root
        or fresh_w2c.checked_transition_root != bodies.checked_population.checked_root
    ):
        raise _fail(_C.SUBCHECK, "transition_bodies", "W2C agreement is not bound to the supplied result")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PrivateSequence:
    """Reconstructed private fold sequence and the process endpoints (FI-4)."""

    pre_attempt_revisions: tuple[int, ...]
    private_final_root: str
    private_final_revision: int
    applied_count: int


def _check_private_sequence_and_checkpoints(
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    bodies: FinlandCheckedTransitionOutcomeBodies | None,
) -> _PrivateSequence | None:
    checkpoint = ingress.checkpoint
    if bodies is None:
        if (
            checkpoint.post_w2c_state_root != checkpoint.pre_w2c_state_root
            or checkpoint.post_w2c_revision != checkpoint.pre_w2c_revision
        ):
            raise _fail(_C.CHECKPOINT, "checkpoint", "no transition ran but the process pair changed")
        return None
    context = bodies.transition_context
    if (
        checkpoint.pre_w2c_state_root != context.before_state_root
        or checkpoint.pre_w2c_revision != context.initial_state_revision
        or bodies.initial_snapshot.snapshot_root != checkpoint.pre_w2c_state_root
    ):
        raise _fail(_C.CHECKPOINT, "checkpoint.pre", "process pre pair does not join the private sequence start")
    expected_root = checkpoint.pre_w2c_state_root
    expected_revision = checkpoint.pre_w2c_revision
    pre_attempt: list[int] = []
    applied = 0
    for index, computation in enumerate(
        bodies.checked_population.population.computations
    ):
        outcome = computation.result.outcome
        if outcome.before_state_root != expected_root:
            raise _fail(_C.REVISION, f"computations[{index}].before_state_root", "private edge does not join its predecessor")
        if outcome.state_revision != expected_revision:
            raise _fail(_C.REVISION, f"computations[{index}].state_revision", "private pre-attempt revision does not equal pre + prior applied")
        pre_attempt.append(expected_revision)
        if type(computation.result) is TransitionApplied:
            expected_root = outcome.after_state_root
            expected_revision += 1
            applied += 1
        elif outcome.after_state_root != expected_root:
            raise _fail(_C.REVISION, f"computations[{index}].after_state_root", "non-applied computation changed the private fold")
    if expected_revision != checkpoint.pre_w2c_revision + applied:
        raise _fail(_C.REVISION, "computations", "private final revision is not pre + applied")
    consumer = bodies.consumer_result
    if type(consumer) is FinlandStructuralReplaceConsumerAccount:
        folded_root = consumer.folded_state.snapshot_root
        if folded_root != expected_root:
            raise _fail(_C.CHECKPOINT, "consumer_result.folded_state", "checked fold does not equal the private final root")
        if folded_root != checkpoint.pre_w2c_state_root:
            if (
                checkpoint.post_w2c_state_root != folded_root
                or checkpoint.post_w2c_revision != checkpoint.pre_w2c_revision + 1
            ):
                raise _fail(_C.CHECKPOINT, "checkpoint.post", "one aggregate installation must yield the folded root at pre + 1")
        elif (
            checkpoint.post_w2c_state_root != checkpoint.pre_w2c_state_root
            or checkpoint.post_w2c_revision != checkpoint.pre_w2c_revision
        ):
            raise _fail(_C.CHECKPOINT, "checkpoint.post", "an unchanged fold installs nothing")
    elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
        if (
            checkpoint.post_w2c_state_root != checkpoint.pre_w2c_state_root
            or checkpoint.post_w2c_revision != checkpoint.pre_w2c_revision
        ):
            raise _fail(_C.CHECKPOINT, "checkpoint.post", "a blocked population installs nothing")
    else:
        raise _fail(_C.SPECIES, "consumer_result", "outside the closed consumer union")
    final = bodies.final_private_fold_snapshot
    if final is not None and final.snapshot_root != expected_root:
        raise _fail(_C.CHECKPOINT, "final_private_fold_snapshot", "does not join the private final root")
    return _PrivateSequence(
        pre_attempt_revisions=tuple(pre_attempt),
        private_final_root=expected_root,
        private_final_revision=expected_revision,
        applied_count=applied,
    )


def _compiled_occurrence(
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    key: FinlandPlanOccurrenceIdentity,
) -> FinlandCompiledExactSectionReplaceOccurrence:
    matches = tuple(
        terminal.occurrence
        for terminal in ingress.checked_handoff.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
        and terminal.occurrence.occurrence_id == key.occurrence_id
        and terminal.occurrence.construction.replace_action_root == key.replace_action_root
    )
    if len(matches) != 1:
        raise _fail(_C.JOIN, "checked_handoff", "positive occurrence does not join exactly one compiled occurrence")
    return matches[0]


def _check_landed_content(
    *,
    path_label: str,
    terminal: TimelineCommittedVersionInput,
    disposition: ReplaceSuccessorInput,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandActualEnactedFixedDatePlanMember,
) -> None:
    subject = computation.subject
    path = terminal.resolved_target_path
    if (
        path != _path_of(tuple(subject.target.address.path))
        or path != _path_of(tuple(member.write_region.address.path))
        or path != disposition.resolved_target_path
    ):
        raise _fail(_C.CONTENT, f"{path_label}.resolved_target_path", "does not equal the checked target")
    returned = computation.returned_snapshot
    witness = computation.live_witness
    if returned is None or witness is None:
        raise _fail(_C.CONTENT, path_label, "applied computation lacks its returned snapshot or witness")
    if witness.canonical_legal_path != path:
        raise _fail(_C.CONTENT, path_label, "live witness canonical path differs")
    afterstate = returned.to_ir_node()
    traversed = ImmutableIRStateSnapshot(
        exclusively_owned_root=_traverse_checked_legal_path(afterstate, path)
    )
    if traversed != terminal.landed_section:
        raise _fail(_C.CONTENT, f"{path_label}.landed_section", "does not equal the traversed afterstate node")
    if traversed != disposition.landed_section or traversed != subject.payload_snapshot:
        raise _fail(_C.CONTENT, f"{path_label}.landed_section", "does not equal the compiled payload")
    if attrs_inclusive_payload_value_root(traversed.to_ir_node()) != subject.payload_value_root:
        raise _fail(_C.CONTENT, f"{path_label}.landed_section", "attrs-inclusive root differs from payload root")
    if (
        returned.snapshot_root != terminal.checked_postcondition_root
        or returned.snapshot_root != terminal.returned_afterstate_root
        or returned.snapshot_root != disposition.checked_postcondition_root
        or returned.snapshot_root != computation.result.outcome.after_state_root
    ):
        raise _fail(_C.CONTENT, f"{path_label}.checked_postcondition_root", "does not equal the returned whole-afterstate root")


def _expected_units(
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    bodies: FinlandCheckedTransitionOutcomeBodies | None,
    sequence: _PrivateSequence | None,
) -> dict[TimelineHistoryInputUnitKey, _ExpectedUnit]:
    plan = ingress.checked_plan
    closed = plan.closed_input
    product = plan.product
    request = ingress.checked_handoff.account.source_population.request
    relations: dict[
        FinlandPlanOccurrenceIdentity, FinlandActualEnactedFixedDateOccurrenceRelation
    ] = {}
    for relation in closed.relations:
        key = FinlandPlanOccurrenceIdentity(
            occurrence_id=relation.terminal.occurrence_id,
            replace_action_root=relation.terminal.replace_action_root,
        )
        if key in relations:
            raise _fail(_C.DENOMINATOR, "checked_plan.closed_input.relations", "duplicate relation")
        relations[key] = relation
    members: dict[
        FinlandPlanOccurrenceIdentity, _IndexedExpectedMember
    ] = {}
    plan_value_root: str | None = None
    if type(product) is Produced:
        plan_value_root = product.plan.plan_value_root
        for index, member in enumerate(product.plan.members):
            members[
                FinlandPlanOccurrenceIdentity(
                    occurrence_id=member.occurrence_id,
                    replace_action_root=member.replace_action_root,
                )
            ] = _IndexedExpectedMember(member_index=index, member=member)
    outer_reason: str | None = None
    if type(product) is PlanUnavailable or type(product) is PlanContradicted:
        outer_reason = product.account.result_reason.value
    expected: dict[TimelineHistoryInputUnitKey, _ExpectedUnit] = {}

    def _add(unit: _ExpectedUnit) -> None:
        key = TimelineHistoryInputUnitKey(
            source_terminal_kind=unit.kind.value,
            input_unit_ref=unit.input_unit_ref,
            input_owner_ref=unit.input_owner_ref,
        )
        if key in expected:
            raise _fail(_C.DENOMINATOR, "checked_plan.closed_input.input_crosswalk", "duplicate input unit")
        expected[key] = unit

    def _unknown(
        kind: TimelineHistoryInputSourceTerminalKind,
        stage: str,
        input_ref: str,
        owner_ref: str | None,
        order: int | None,
        unresolved_root: str,
        reason: str,
    ) -> _ExpectedUnit:
        return _ExpectedUnit(
            stage=stage,
            kind=kind,
            input_unit_ref=input_ref,
            input_owner_ref=owner_ref,
            source_member_order=order,
            compiled_occurrence_root=None,
            plan_member_ref=None,
            plan_value_root=None,
            outcome_root=None,
            transition_check_root=None,
            disposition_root=None,
            idempotence_account_root=None,
            exclusion_relation_root=None,
            upstream_unresolved_root=unresolved_root,
            outer_result_reason=None,
            write_region=None,
            dependency_paths=None,
            known_instant=None,
            reason_codes=(reason,),
            state_revision=None,
            member_index=None,
        )

    joined_members = 0
    for row in closed.input_crosswalk:
        owner = row.owner_kind
        if owner is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE:
            if row.owner_ref is None or row.source_member_order is None:
                raise _fail(_C.DENOMINATOR, "input_crosswalk", "positive row lacks owner or order")
            key = FinlandPlanOccurrenceIdentity(
                occurrence_id=row.input_ref,
                replace_action_root=row.owner_ref,
            )
            relation = relations.get(key)
            if relation is None:
                raise _fail(_C.JOIN, "input_crosswalk", "positive row has no relation")
            occurrence = _compiled_occurrence(ingress, key)
            terminal = relation.terminal
            region = _path_of(tuple(occurrence.construction.target.address.path))
            if type(terminal) is IncludedFixedDateOccurrence:
                if _path_of(tuple(terminal.write_region.address.path)) != region:
                    raise _fail(_C.JOIN, "input_crosswalk", "included write region differs from the compiled target")
                planned = members.get(key)
                if planned is None:
                    if outer_reason is None:
                        raise _fail(_C.JOIN, "input_crosswalk", "included occurrence is neither planned nor outer-blocked")
                    _add(
                        _ExpectedUnit(
                            stage="member",
                            kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
                            input_unit_ref=row.input_ref,
                            input_owner_ref=row.owner_ref,
                            source_member_order=row.source_member_order,
                            compiled_occurrence_root=occurrence.occurrence_id,
                            plan_member_ref=None,
                            plan_value_root=None,
                            outcome_root=None,
                            transition_check_root=None,
                            disposition_root=None,
                            idempotence_account_root=None,
                            exclusion_relation_root=None,
                            upstream_unresolved_root=relation.relation_root,
                            outer_result_reason=outer_reason,
                            write_region=region,
                            dependency_paths=(),
                            known_instant=None,
                            reason_codes=(outer_reason,),
                            state_revision=None,
                            member_index=None,
                        )
                    )
                    continue
                if bodies is None or sequence is None or plan_value_root is None:
                    raise _fail(_C.JOIN, "transition_bodies", "produced member lacks W2C bodies")
                index, member = planned.member_index, planned.member
                joined_members += 1
                computations = bodies.checked_population.population.computations
                dispositions = bodies.consumer_result.dispositions
                agreements = bodies.checked_population.agreements
                if index >= len(computations) or index >= len(dispositions):
                    raise _fail(_C.JOIN, "transition_bodies", "member lacks its computation or disposition")
                computation = computations[index]
                disposition = dispositions[index]
                if (
                    computation.subject.plan_member != member
                    or disposition.subject != computation.subject
                    or type(disposition) is not _EXPECTED_DISPOSITION_BY_RESULT[type(computation.result)]
                    or disposition.transition_check_root != agreements[index].check_root
                    or disposition.outcome_root != computation.result.outcome.outcome_root
                ):
                    raise _fail(_C.JOIN, f"dispositions[{index}]", "disposition does not join the member's checked computation")
                if _path_of(tuple(member.write_region.address.path)) != region:
                    raise _fail(_C.JOIN, f"plan.members[{index}]", "member write region differs from the compiled target")
                if type(disposition) is ReplaceSuccessorInput:
                    kind = _K.REPLACE_SUCCESSOR_INPUT
                    idempotence_root = None
                    unresolved_root = None
                    dependency: tuple[str, ...] | None = None
                    reasons: tuple[str, ...] | None = None
                elif type(disposition) is ReplaceBenignHeadPreserved:
                    kind = _K.REPLACE_BENIGN_HEAD_PRESERVED
                    idempotence_root = disposition.idempotence_account.account_root
                    unresolved_root = None
                    dependency = None
                    reasons = None
                else:
                    kind = _NEGATIVE_KINDS[type(disposition)]
                    unresolved = disposition.unresolved
                    if unresolved is None:
                        raise _fail(_C.JOIN, f"dispositions[{index}]", "negative disposition lacks unresolved effect")
                    idempotence_root = None
                    unresolved_root = unresolved.unresolved_root
                    dependency = unresolved.dependency_paths
                    reasons = unresolved.reason_codes
                _add(
                    _ExpectedUnit(
                        stage="member",
                        kind=kind,
                        input_unit_ref=row.input_ref,
                        input_owner_ref=row.owner_ref,
                        source_member_order=member.source_member_order,
                        compiled_occurrence_root=occurrence.occurrence_id,
                        plan_member_ref=member.member_ref,
                        plan_value_root=plan_value_root,
                        outcome_root=disposition.outcome_root,
                        transition_check_root=disposition.transition_check_root,
                        disposition_root=disposition.disposition_root,
                        idempotence_account_root=idempotence_root,
                        exclusion_relation_root=None,
                        upstream_unresolved_root=unresolved_root,
                        outer_result_reason=None,
                        write_region=region,
                        dependency_paths=dependency,
                        known_instant=member.effective_date,
                        reason_codes=reasons,
                        state_revision=sequence.pre_attempt_revisions[index],
                        member_index=index,
                    )
                )
            elif type(terminal) in _EXCLUSION_KINDS:
                _add(
                    _ExpectedUnit(
                        stage="member",
                        kind=_EXCLUSION_KINDS[type(terminal)],
                        input_unit_ref=row.input_ref,
                        input_owner_ref=row.owner_ref,
                        source_member_order=row.source_member_order,
                        compiled_occurrence_root=occurrence.occurrence_id,
                        plan_member_ref=None,
                        plan_value_root=None,
                        outcome_root=None,
                        transition_check_root=None,
                        disposition_root=None,
                        idempotence_account_root=None,
                        exclusion_relation_root=relation.relation_root,
                        upstream_unresolved_root=None,
                        outer_result_reason=None,
                        write_region=None,
                        dependency_paths=None,
                        known_instant=None,
                        reason_codes=None,
                        state_revision=None,
                        member_index=None,
                    )
                )
            elif type(terminal) in _CLOSURE_NEGATIVE_KINDS:
                kind = _CLOSURE_NEGATIVE_KINDS[type(terminal)]
                _add(
                    _ExpectedUnit(
                        stage="member",
                        kind=kind,
                        input_unit_ref=row.input_ref,
                        input_owner_ref=row.owner_ref,
                        source_member_order=row.source_member_order,
                        compiled_occurrence_root=occurrence.occurrence_id,
                        plan_member_ref=None,
                        plan_value_root=None,
                        outcome_root=None,
                        transition_check_root=None,
                        disposition_root=None,
                        idempotence_account_root=None,
                        exclusion_relation_root=None,
                        upstream_unresolved_root=relation.relation_root,
                        outer_result_reason=None,
                        write_region=region,
                        dependency_paths=(),
                        known_instant=None,
                        reason_codes=(kind.value,),
                        state_revision=None,
                        member_index=None,
                    )
                )
            else:
                raise _fail(_C.SPECIES, "checked_plan.closed_input.relations", "relation terminal outside the closed union")
        elif owner is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER:
            if row.owner_ref is None:
                raise _fail(_C.DENOMINATOR, "input_crosswalk", "non-positive row lacks its owner")
            _add(_unknown(_K.W2A_NON_POSITIVE_MEMBER, "member", row.input_ref, row.owner_ref, row.source_member_order, row.owner_ref, owner.value))
        elif owner is FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT:
            _add(_unknown(_K.UNREADABLE_NON_POSITIVE_MEMBER_SLOT, "member", row.input_ref, None, None, row.input_ref, owner.value))
        elif owner is FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL:
            _add(_unknown(_K.W2A_UPSTREAM_RESIDUAL, "account_residual", row.input_ref, None, None, row.input_ref, owner.value))
        elif owner is FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT:
            _add(_unknown(_K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT, "account_residual", row.input_ref, None, None, row.input_ref, owner.value))
        else:
            raise _fail(_C.SPECIES, "input_crosswalk", "owner kind outside the closed union")
    if joined_members != len(members):
        raise _fail(_C.DENOMINATOR, "plan.members", "a produced plan member has no crosswalk row")
    if bodies is not None and (
        len(bodies.consumer_result.dispositions) != len(members)
        or len(bodies.checked_population.population.computations) != len(members)
    ):
        raise _fail(_C.DENOMINATOR, "transition_bodies", "W2C rows exceed the produced plan members")
    for residual in closed.residuals:
        _add(_unknown(_K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL, "account_residual", residual.witness_commitment_root, None, None, residual.witness_commitment_root, residual.reason_code.value))
    if request.affecting_work_id != request.affecting_work_id.strip():
        raise _fail(_C.JOIN, "request", "affecting work is not canonical text")
    return expected


def _terminal_source_member_order(terminal: TimelineHistoryInputTerminal) -> int | None:
    if type(terminal) is TimelineCommittedVersionInput:
        return terminal.source_member_order
    if type(terminal) is TimelineBenignNoWriteInput:
        return terminal.source_member_order
    if type(terminal) is TimelineProvedExclusionInput:
        return terminal.source_member_order
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return terminal.source_member_order
    if type(terminal) is TimelineInvalidOrUnreadableInput:
        return None
    raise _fail(_C.SPECIES, "terminal", "terminal is outside the closed history input union")


def _terminal_input_owner_ref(terminal: TimelineHistoryInputTerminal) -> str | None:
    if type(terminal) is TimelineCommittedVersionInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineBenignNoWriteInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineProvedExclusionInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineInvalidOrUnreadableInput:
        return None
    raise _fail(_C.SPECIES, "terminal", "terminal is outside the closed history input union")


def _check_terminal_against_unit(
    *,
    path: str,
    terminal: TimelineHistoryInputTerminal,
    unit: _ExpectedUnit,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    bodies: FinlandCheckedTransitionOutcomeBodies | None,
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> None:
    request = ingress.checked_handoff.account.source_population.request
    if terminal.source_terminal_kind is not unit.kind:
        raise _fail(_C.JOIN, f"{path}.source_terminal_kind", "terminal kind does not follow the reconstructed unit")
    if terminal.profile_id != FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID:
        raise _fail(_C.JOIN, f"{path}.profile_id", "profile is not the whole-section Replace ingress profile")
    if terminal.affected_work_id != request.affected_work_id:
        raise _fail(_C.JOIN, f"{path}.affected_work_id", "does not equal the W2A affected work")
    if _terminal_source_member_order(terminal) != unit.source_member_order:
        raise _fail(_C.JOIN, f"{path}.source_member_order", "does not equal the crosswalk order")
    if type(terminal) is TimelineCommittedVersionInput:
        if unit.member_index is None or bodies is None:
            raise _fail(_C.JOIN, path, "committed terminal has no produced member")
        disposition = bodies.consumer_result.dispositions[unit.member_index]
        computation = bodies.checked_population.population.computations[unit.member_index]
        if type(disposition) is not ReplaceSuccessorInput:
            raise _fail(_C.JOIN, path, "committed terminal does not follow an applied disposition")
        member = computation.subject.plan_member
        if (
            terminal.affecting_work_id != member.affecting_work_id
            or terminal.compiled_occurrence_root != unit.compiled_occurrence_root
            or terminal.plan_value_root != unit.plan_value_root
            or terminal.plan_member_ref != unit.plan_member_ref
            or terminal.checked_transition_outcome_root != unit.outcome_root
            or terminal.transition_check_root != unit.transition_check_root
            or terminal.disposition_root != unit.disposition_root
            or terminal.transition_instant != unit.known_instant
            or terminal.state_revision != unit.state_revision
        ):
            raise _fail(_C.JOIN, path, "committed terminal facts do not join the checked bodies")
        _check_landed_content(
            path_label=path,
            terminal=terminal,
            disposition=disposition,
            computation=computation,
            member=member,
        )
        return
    if type(terminal) is TimelineBenignNoWriteInput:
        if unit.member_index is None or bodies is None:
            raise _fail(_C.JOIN, path, "benign terminal has no produced member")
        disposition = bodies.consumer_result.dispositions[unit.member_index]
        computation = bodies.checked_population.population.computations[unit.member_index]
        if type(disposition) is not ReplaceBenignHeadPreserved:
            raise _fail(_C.JOIN, path, "benign terminal does not follow a benign disposition")
        member = computation.subject.plan_member
        if (
            terminal.affecting_work_id != member.affecting_work_id
            or terminal.compiled_occurrence_root != unit.compiled_occurrence_root
            or terminal.plan_value_root != unit.plan_value_root
            or terminal.plan_member_ref != unit.plan_member_ref
            or terminal.checked_transition_outcome_root != unit.outcome_root
            or terminal.transition_check_root != unit.transition_check_root
            or terminal.disposition_root != unit.disposition_root
            or terminal.idempotence_account_root != unit.idempotence_account_root
            or terminal.transition_instant != unit.known_instant
            or terminal.state_revision != unit.state_revision
            or terminal.resolved_target_path != unit.write_region
        ):
            raise _fail(_C.JOIN, path, "benign terminal facts do not join the checked bodies")
        proof = disposition.idempotence_account
        if (
            proof.terminal is not FinlandExactReplaceIdempotenceTerminal.PROVED
            or disposition.before_state_root != disposition.after_state_root
            or proof != computation.result.outcome.idempotence_account
        ):
            raise _fail(_C.INFLUENCE, path, "benign terminal lacks the complete idempotence proof")
        _ = check_finland_exact_replace_idempotence_account(
            proof,
            subject=computation.subject,
        )
        return
    if type(terminal) is TimelineProvedExclusionInput:
        if (
            terminal.affecting_work_id != request.affecting_work_id
            or terminal.compiled_occurrence_root != unit.compiled_occurrence_root
            or terminal.exclusion_relation_root != unit.exclusion_relation_root
            or terminal.input_owner_ref != unit.input_owner_ref
        ):
            raise _fail(_C.JOIN, path, "exclusion terminal facts do not join the checked relation")
        return
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        if (
            terminal.input_owner_ref != unit.input_owner_ref
            or terminal.affecting_work_id != request.affecting_work_id
            or terminal.compiled_occurrence_root != unit.compiled_occurrence_root
            or terminal.plan_member_ref != unit.plan_member_ref
            or terminal.checked_transition_outcome_root != unit.outcome_root
            or terminal.outer_result_reason != unit.outer_result_reason
            or terminal.upstream_unresolved_root != unit.upstream_unresolved_root
            or terminal.reason_codes != unit.reason_codes
        ):
            raise _fail(_C.JOIN, path, "unresolved terminal facts do not join the checked bodies")
        scope = terminal.scope
        if unit.write_region is None:
            if type(scope) is not UnknownInfluenceScope:
                raise _fail(_C.INFLUENCE, f"{path}.scope", "must be explicitly unknown")
        elif (
            type(scope) is not ExactInfluenceScope
            or scope.write_region != unit.write_region
            or scope.dependency_paths != unit.dependency_paths
        ):
            raise _fail(_C.INFLUENCE, f"{path}.scope", "does not carry the exact write region")
        activation = terminal.activation
        if unit.known_instant is None:
            if type(activation) is not UnknownEffectiveInstant:
                raise _fail(_C.INFLUENCE, f"{path}.activation", "must be explicitly unknown")
        elif type(activation) is not KnownEffectiveInstant or activation.value != unit.known_instant:
            raise _fail(_C.INFLUENCE, f"{path}.activation", "does not carry the plan member instant")
        matching: list[TimelineRequiredEffectInfluence] = [
            influence
            for influence in account.influence_account.influences
            if influence.history_input_terminal_root == terminal.terminal_root
        ]
        if len(matching) != 1:
            raise _fail(_C.INFLUENCE, path, "unresolved terminal does not own exactly one influence")
        influence = matching[0]
        if (
            influence.scope != scope
            or influence.activation != activation
            or influence.upstream_unresolved_root != terminal.upstream_unresolved_root
            or influence.affected_work_id != terminal.affected_work_id
            or influence.reason_codes != terminal.reason_codes
        ):
            raise _fail(_C.INFLUENCE, path, "influence does not project its unresolved terminal")
        return
    raise _fail(_C.SPECIES, path, "terminal is outside the closed history input union")


def _check_ingress_or_raise(
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> None:
    if type(ingress) is not FinlandCheckedTransitionHistoryIngressInput:
        raise _fail(_C.SPECIES, "ingress", "must be the exact ingress input")
    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise _fail(_C.SPECIES, "account", "must be the exact Core-neutral account")
    influence_account = account.influence_account
    if type(influence_account) is not TimelineRequiredEffectInfluenceAccount:
        raise _fail(
            _C.SPECIES,
            "account.influence_account",
            "must be the exact Core influence-account species",
        )
    if type(influence_account.influences) is not tuple or any(
        type(influence) is not TimelineRequiredEffectInfluence
        for influence in influence_account.influences
    ):
        raise _fail(
            _C.SPECIES,
            "account.influence_account.influences",
            "must be an exact tuple of exact influence species",
        )
    if (
        type(influence_account.influence_count) is not int
        or influence_account.influence_count != len(influence_account.influences)
    ):
        raise _fail(
            _C.INFLUENCE,
            "account.influence_account.influence_count",
            "retained count does not equal the supplied influence population",
        )
    bodies = ingress.transition_bodies
    product = ingress.checked_plan.product
    requires = type(product) is Produced and bool(product.plan.members)
    if requires and bodies is None:
        raise _fail(_C.JOIN, "transition_bodies", "a produced plan with members requires W2C bodies")
    if not requires and bodies is not None:
        raise _fail(_C.JOIN, "transition_bodies", "W2C bodies supplied without a produced member")
    if bodies is not None and bodies.transition_context.checked_plan != ingress.checked_plan:
        raise _fail(_C.JOIN, "transition_bodies.transition_context", "does not join the checked plan")
    _check_subchecks(ingress, bodies)
    sequence = _check_private_sequence_and_checkpoints(ingress, bodies)
    expected = _expected_units(ingress, bodies, sequence)
    request = ingress.checked_handoff.account.source_population.request
    if (
        account.profile_id != FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID
        or account.affecting_work_id != request.affecting_work_id
        or account.affected_work_id != request.affected_work_id
    ):
        raise _fail(_C.JOIN, "account", "account anchors do not join the W2A request")
    binding = ingress.checked_plan.closed_input.w2a_binding
    coverage = ingress.checked_handoff.account.coverage
    if (
        account.member_terminal_count != binding.input_member_total
        or account.member_terminal_count != coverage.input_member_total
    ):
        raise _fail(_C.DENOMINATOR, "account.member_terminal_count", "does not equal the W2A input member total")
    expected_residual_total = (
        binding.upstream_residual_terminal_total
        + len(ingress.checked_plan.closed_input.residuals)
        + 0
    )
    if account.account_residual_terminal_count != expected_residual_total:
        raise _fail(_C.DENOMINATOR, "account.account_residual_terminal_count", "does not equal W2A residual + W2B closure + W2C account-only totals")
    seen: set[TimelineHistoryInputUnitKey] = set()
    for stage_name, terminals, stage in (
        ("member_terminals", account.member_terminals, "member"),
        ("account_residual_terminals", account.account_residual_terminals, "account_residual"),
    ):
        for index, terminal in enumerate(terminals):
            path = f"account.{stage_name}[{index}]"
            key = TimelineHistoryInputUnitKey(
                source_terminal_kind=terminal.source_terminal_kind.value,
                input_unit_ref=terminal.input_unit_ref,
                input_owner_ref=_terminal_input_owner_ref(terminal),
            )
            unit = expected.get(key)
            if unit is None:
                raise _fail(_C.DENOMINATOR, path, "terminal has no reconstructed input unit")
            if unit.stage != stage:
                raise _fail(_C.DENOMINATOR, path, "terminal is in the wrong stage")
            if key in seen:
                raise _fail(_C.DENOMINATOR, path, "duplicate terminal for one input unit")
            seen.add(key)
            _check_terminal_against_unit(
                path=path,
                terminal=terminal,
                unit=unit,
                ingress=ingress,
                bodies=bodies,
                account=account,
            )
    if seen != set(expected):
        raise _fail(_C.DENOMINATOR, "account", "a reconstructed input unit has no terminal")
    if account.influence_count != account.unresolved_required_effect_terminal_count:
        raise _fail(_C.INFLUENCE, "account.influence_count", "does not equal the unresolved terminal count")
    roots = account.source_account_roots
    if type(roots) is not TimelineCheckedTransitionSourceAccountRoots:
        raise _fail(
            _C.JOIN,
            "account.source_account_roots",
            "checked ingress requires the closed checked-stage source account roots arm",
        )
    expected_transition_root = None if bodies is None else bodies.checked_population.checked_root
    expected_disposition_root: str | None = None
    if bodies is not None:
        consumer = bodies.consumer_result
        if type(consumer) is FinlandStructuralReplaceConsumerAccount:
            expected_disposition_root = consumer.account_root
        elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
            expected_disposition_root = consumer.blocked_root
    expected_plan_value_root = product.plan.plan_value_root if type(product) is Produced else None
    if (
        roots.checked_input_account_root != ingress.checked_handoff.account.account_root
        or roots.checked_closure_root != ingress.checked_plan.closed_input.closed_input_root
        or roots.checked_plan_account_root != product.account.account_root
        or roots.plan_value_root != expected_plan_value_root
        or roots.checked_transition_root != expected_transition_root
        or roots.checked_disposition_root != expected_disposition_root
    ):
        raise _fail(_C.JOIN, "account.source_account_roots", "do not join the supplied checked bodies")


def check_finland_checked_transition_history_ingress(
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    account: TimelineCheckedTransitionHistoryInputAccount,
    expected_source_wave: TimelineHistoryCompositionExpectedWave | None = None,
    proposed_wave_evidence: TimelineHistoryCompositionWaveEvidence | None = None,
) -> FinlandCheckedTransitionHistoryIngressCheckResult:
    """Return the typed Finland agreement/disagreement for one exact frame."""

    try:
        _check_ingress_or_raise(ingress=ingress, account=account)
        if expected_source_wave is not None:
            _check_expected_source_wave(
                ingress=ingress,
                expected=expected_source_wave,
            )
        if proposed_wave_evidence is not None:
            if expected_source_wave is None:
                raise _fail(
                    _C.DENOMINATOR,
                    "proposed_wave_evidence.source_subject_root",
                    "sequence evidence requires the separately retained source/plan denominator",
                )
            _check_proposed_wave_evidence(
                ingress=ingress,
                account=account,
                expected_source_wave=expected_source_wave,
                proposed=proposed_wave_evidence,
            )
    except _IngressCheckFailure as failure:
        return FinlandCheckedTransitionHistoryIngressDisagreement(
            code=failure.code,
            path=failure.path,
            detail=str(failure)[:400] or type(failure).__name__,
        )
    except (TypeError, ValueError) as error:
        return FinlandCheckedTransitionHistoryIngressDisagreement(
            code=_C.JOIN,
            path="ingress",
            detail=str(error)[:400] or type(error).__name__,
        )
    bodies = ingress.transition_bodies
    transition_root = None if bodies is None else bodies.checked_population.checked_root
    disposition_root: str | None = None
    if bodies is not None:
        consumer = bodies.consumer_result
        if type(consumer) is FinlandStructuralReplaceConsumerAccount:
            disposition_root = consumer.account_root
        elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
            disposition_root = consumer.blocked_root
        else:
            raise TypeError("consumer result changed species during the ingress check")
    return FinlandCheckedTransitionHistoryIngressAgreement(
        history_input_account_root=account.history_input_account_root,
        checkpoint_expectation_root=ingress.checkpoint.expectation_root,
        checked_input_account_root=ingress.checked_handoff.account.account_root,
        checked_closure_root=ingress.checked_plan.closed_input.closed_input_root,
        checked_plan_account_root=ingress.checked_plan.product.account.account_root,
        checked_transition_root=transition_root,
        checked_disposition_root=disposition_root,
        committed_version_terminal_count=account.committed_version_terminal_count,
        influence_count=account.influence_count,
        checked_sequence_evidence_root=(
            None
            if proposed_wave_evidence is None
            else proposed_wave_evidence.sequence_evidence_root
        ),
    )


def _check_proposed_wave_evidence(
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    account: TimelineCheckedTransitionHistoryInputAccount,
    expected_source_wave: TimelineHistoryCompositionExpectedWave,
    proposed: TimelineHistoryCompositionWaveEvidence,
) -> None:
    """Join the neutral sequence projection to every retained FI body."""

    if type(proposed) is not TimelineHistoryCompositionWaveEvidence:
        raise _fail(
            _C.SPECIES,
            "proposed_wave_evidence",
            "must be the exact Core-neutral wave evidence",
        )
    if proposed.account != account:
        raise _fail(
            _C.JOIN,
            "proposed_wave_evidence.account",
            "does not equal the independently received history account",
        )
    checkpoint = ingress.checkpoint
    if proposed.source_subject_root != expected_source_wave.source_subject_root:
        raise _fail(
            _C.CHECKPOINT,
            "proposed_wave_evidence.source_subject_root",
            "does not equal the process-owned source/checkpoint fact",
        )
    if proposed.process_pre_state_root != checkpoint.pre_w2c_state_root:
        raise _fail(
            _C.CHECKPOINT,
            "proposed_wave_evidence.process_pre_state_root",
            "does not equal the process-owned source/checkpoint fact",
        )
    if proposed.process_pre_revision != checkpoint.pre_w2c_revision:
        raise _fail(
            _C.CHECKPOINT,
            "proposed_wave_evidence.process_pre_revision",
            "does not equal the process-owned source/checkpoint fact",
        )
    if proposed.process_post_state_root != checkpoint.post_w2c_state_root:
        raise _fail(
            _C.CHECKPOINT,
            "proposed_wave_evidence.process_post_state_root",
            "does not equal the process-owned source/checkpoint fact",
        )
    if proposed.process_post_revision != checkpoint.post_w2c_revision:
        raise _fail(
            _C.CHECKPOINT,
            "proposed_wave_evidence.process_post_revision",
            "does not equal the process-owned source/checkpoint fact",
        )

    bodies = ingress.transition_bodies
    roots = account.source_account_roots
    if (
        bodies is None
        or type(roots) is not TimelineCheckedTransitionSourceAccountRoots
        or roots.checked_disposition_root is None
    ):
        raise _fail(
            _C.JOIN,
            "proposed_wave_evidence.consumer_result_root",
            "mandatory wave consumer claim lacks retained transition bodies and a checked disposition account",
        )
    consumer = bodies.consumer_result
    if type(consumer) is FinlandStructuralReplaceConsumerAccount:
        expected_consumer_root = consumer.account_root
        expected_consumer_disposition = (
            TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
            if checkpoint.post_w2c_state_root != checkpoint.pre_w2c_state_root
            else TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
        )
    elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
        expected_consumer_root = consumer.blocked_root
        expected_consumer_disposition = TimelineCompositionConsumerDisposition.BLOCKED
    else:
        raise _fail(
            _C.SPECIES,
            "transition_bodies.consumer_result",
            "consumer result is outside the closed union",
        )
    if proposed.consumer_result_root != expected_consumer_root:
        raise _fail(
            _C.JOIN,
            "proposed_wave_evidence.consumer_result_root",
            "does not equal the retained consumer result root",
        )
    if proposed.consumer_disposition is not expected_consumer_disposition:
        raise _fail(
            _C.SPECIES,
            "proposed_wave_evidence.consumer_disposition",
            "does not equal the retained consumer result species/checkpoint relation",
        )

    terminals = (*account.member_terminals, *account.account_residual_terminals)
    if len(proposed.members) != len(terminals):
        raise _fail(
            _C.DENOMINATOR,
            "proposed_wave_evidence.members",
            "does not retain every received member and residual terminal",
        )
    if tuple(member.terminal_root for member in proposed.members) != tuple(
        terminal.terminal_root for terminal in terminals
    ):
        raise _fail(
            _C.DENOMINATOR,
            "proposed_wave_evidence.members",
            "does not preserve exact terminal membership and order",
        )

    computations = bodies.checked_population.population.computations
    computations_by_plan_ref: dict[
        str, FinlandStructuralReplaceTransitionComputation
    ] = {}
    for computation in computations:
        plan_member_ref = computation.subject.plan_member.member_ref
        if plan_member_ref in computations_by_plan_ref:
            raise _fail(
                _C.DENOMINATOR,
                "transition_bodies.computations",
                "duplicates a retained plan-member computation",
            )
        computations_by_plan_ref[plan_member_ref] = computation

    for index, (member, terminal) in enumerate(
        zip(proposed.members, terminals, strict=True)
    ):
        path = f"proposed_wave_evidence.members[{index}]"
        expected_plan_ref: str | None = None
        expected_outcome_root: str | None = None
        if type(terminal) is TimelineCommittedVersionInput:
            expected_plan_ref = terminal.plan_member_ref
            expected_outcome_root = terminal.checked_transition_outcome_root
        elif type(terminal) is TimelineBenignNoWriteInput:
            expected_plan_ref = terminal.plan_member_ref
            expected_outcome_root = terminal.checked_transition_outcome_root
        elif type(terminal) is TimelineRequiredEffectUnresolvedInput:
            expected_plan_ref = terminal.plan_member_ref
            expected_outcome_root = terminal.checked_transition_outcome_root

        computation: FinlandStructuralReplaceTransitionComputation | None = None
        expected_disposition = TimelineCompositionMemberDisposition.NOT_ATTEMPTED
        expected_sequence_index: int | None = None
        expected_before_root: str | None = None
        expected_after_root: str | None = None
        expected_revision: int | None = None
        if expected_outcome_root is not None:
            if expected_plan_ref is None:
                raise _fail(
                    _C.JOIN,
                    path,
                    "attempted terminal lacks its retained plan-member reference",
                )
            computation = computations_by_plan_ref.get(expected_plan_ref)
            if computation is None:
                raise _fail(
                    _C.DENOMINATOR,
                    path,
                    "attempted terminal has no retained computation",
                )
            outcome = computation.result.outcome
            if outcome.outcome_root != expected_outcome_root:
                raise _fail(
                    _C.JOIN,
                    f"{path}.checked_transition_outcome_root",
                    "does not equal the retained computation outcome",
                )
            if type(computation.result) is TransitionApplied:
                expected_disposition = TimelineCompositionMemberDisposition.APPLIED
            elif type(computation.result) is TransitionBenignNoWrite:
                expected_disposition = TimelineCompositionMemberDisposition.BENIGN
            elif type(computation.result) in {
                TransitionRejected,
                TransitionWithheld,
                TransitionUnavailable,
                TransitionContradicted,
            }:
                expected_disposition = TimelineCompositionMemberDisposition.NEGATIVE
            else:
                raise _fail(
                    _C.SPECIES,
                    f"transition_bodies.computations[{index}].result",
                    "computation result is outside the closed transition union",
                )
            expected_sequence_index = computation.attempt.attempt_order
            expected_before_root = outcome.before_state_root
            expected_after_root = outcome.after_state_root
            expected_revision = outcome.state_revision

        if (
            member.source_terminal_kind is not terminal.source_terminal_kind
            or member.input_unit_ref != terminal.input_unit_ref
            or member.input_owner_ref != _terminal_input_owner_ref(terminal)
            or member.source_member_order != _terminal_source_member_order(terminal)
            or member.terminal_root != terminal.terminal_root
            or member.plan_member_ref != expected_plan_ref
            or member.checked_transition_outcome_root != expected_outcome_root
            or member.disposition is not expected_disposition
            or member.sequence_index != expected_sequence_index
            or member.private_before_state_root != expected_before_root
            or member.private_after_state_root != expected_after_root
            or member.private_pre_attempt_revision != expected_revision
        ):
            raise _fail(
                _C.JOIN,
                path,
                "neutral member facts differ from the retained terminal/computation relation",
            )


def _check_expected_source_wave(
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    expected: TimelineHistoryCompositionExpectedWave,
) -> None:
    """Independently rebuild the pre-outcome source/plan denominator."""

    if type(expected) is not TimelineHistoryCompositionExpectedWave:
        raise TypeError("expected source wave must be an exact typed carrier")
    handoff = ingress.checked_handoff
    plan = ingress.checked_plan
    crosswalk = plan.closed_input.input_crosswalk
    residual_kinds = {
        FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
        FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
    }
    member_rows = tuple(row for row in crosswalk if row.owner_kind not in residual_kinds)
    positioned = tuple(
        sorted(
            (row for row in member_rows if row.source_member_order is not None),
            key=lambda row: row.source_member_order,
        )
    )
    unpositioned = tuple(
        sorted(
            (row for row in member_rows if row.source_member_order is None),
            key=lambda row: row.input_ref,
        )
    )
    residual_refs = tuple(
        sorted(
            [row.input_ref for row in crosswalk if row.owner_kind in residual_kinds]
            + [
                residual.witness_commitment_root
                for residual in plan.closed_input.residuals
            ]
        )
    )
    product = plan.product
    plan_members = product.plan.members if type(product) is Produced else ()
    plan_value_root = product.plan.plan_value_root if type(product) is Produced else None
    effective_date = (
        product.plan.waves[0].effective_dates[0]
        if type(product) is Produced and product.plan.waves
        else None
    )
    request = handoff.account.source_population.request
    def denominator_mismatch(field_name: str) -> _IngressCheckFailure:
        return _fail(
            _C.DENOMINATOR,
            f"expected_source_wave.{field_name}",
            "retained source/plan denominator differs from the supplied upstream bodies",
        )

    if expected.affecting_work_id != request.affecting_work_id:
        raise denominator_mismatch("affecting_work_id")
    if expected.affected_work_id != request.affected_work_id:
        raise denominator_mismatch("affected_work_id")
    if expected.checked_input_account_root != handoff.account.account_root:
        raise denominator_mismatch("checked_input_account_root")
    if expected.checked_closure_root != plan.closed_input.closed_input_root:
        raise denominator_mismatch("checked_closure_root")
    if expected.checked_plan_account_root != product.account.account_root:
        raise denominator_mismatch("checked_plan_account_root")
    if expected.plan_value_root != plan_value_root:
        raise denominator_mismatch("plan_value_root")
    if expected.effective_date != effective_date:
        raise denominator_mismatch("effective_date")
    if expected.source_member_refs != tuple(row.input_ref for row in positioned):
        raise denominator_mismatch("source_member_refs")
    if expected.unpositioned_source_member_refs != tuple(
        row.input_ref for row in unpositioned
    ):
        raise denominator_mismatch("unpositioned_source_member_refs")
    if expected.account_residual_refs != residual_refs:
        raise denominator_mismatch("account_residual_refs")
    if expected.plan_member_refs != tuple(member.member_ref for member in plan_members):
        raise denominator_mismatch("plan_member_refs")
    if expected.plan_member_source_refs != tuple(
        member.occurrence_id for member in plan_members
    ):
        raise denominator_mismatch("plan_member_source_refs")


@dataclass(frozen=True, slots=True, kw_only=True)
class FinlandParentCompositionReceivingAgreement:
    """FI-side check result for the exact captured and prepared parent input."""

    expected_population: FinlandParentSourcePopulation
    candidate: FinlandParentCompositionReceivingCandidate
    prepared_input_relation: TimelineParentCompilerInputRelation

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("parent agreement requires the exact frozen population")
        if type(self.candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("parent agreement requires the exact actual candidate")
        if type(self.prepared_input_relation) is not TimelineParentCompilerInputRelation:
            raise TypeError("parent agreement requires exact prepared-input custody")


FinlandParentCompositionReceivingCheckResult = (
    FinlandParentCompositionReceivingAgreement
    | FinlandParentOutsideCompositionAgreement
    | FinlandParentOutsideOrdinaryCompositionAgreement
    | FinlandParentCompositionReceivingDisagreement
    | FinlandParentOutsideCompositionDisagreement
    | FinlandParentOutsideOrdinaryCompositionDisagreement
)


FinlandParentOutsideCompositionCheckResult = (
    FinlandParentOutsideCompositionAgreement
    | FinlandParentOutsideCompositionDisagreement
)

FinlandParentOutsideOrdinaryCompositionCheckResult = (
    FinlandParentOutsideOrdinaryCompositionAgreement
    | FinlandParentOutsideOrdinaryCompositionDisagreement
)


class FinlandParentOutsideCompositionOutcomeRefusal(ValueError):
    """Retain Outside disagreement without inventing checked Core custody."""

    __slots__ = ("finland_disagreement",)

    def __init__(
        self,
        *,
        finland_disagreement: FinlandParentOutsideCompositionDisagreement,
    ) -> None:
        if type(finland_disagreement) is not FinlandParentOutsideCompositionDisagreement:
            raise TypeError("Outside outcome refusal requires Outside disagreement")
        self.finland_disagreement = finland_disagreement
        super().__init__("Finland whole-parent Outside composition receiving refused")


class FinlandParentOutsideOrdinaryCompositionOutcomeRefusal(ValueError):
    """Retain Outside-ordinary disagreement without inventing Core custody."""

    __slots__ = ("finland_disagreement",)

    def __init__(
        self,
        *,
        finland_disagreement: FinlandParentOutsideOrdinaryCompositionDisagreement,
    ) -> None:
        if type(finland_disagreement) is not FinlandParentOutsideOrdinaryCompositionDisagreement:
            raise TypeError("Outside-ordinary outcome refusal requires exact disagreement")
        self.finland_disagreement = finland_disagreement
        super().__init__(
            "Finland whole-parent Outside-ordinary composition receiving refused"
        )


def _same_typed_occurrence_refs[T](left: tuple[T, ...], right: tuple[T, ...]) -> bool:
    return (
        type(left) is tuple
        and type(right) is tuple
        and len(left) == len(right)
        and all(a is b for a, b in zip(left, right, strict=True))
    )


def _parent_history_account_joins_terminal_source(
    *,
    account: TimelineCheckedTransitionHistoryInputAccount,
    terminal: FinlandParentSourceProcessTerminal,
    parent_id: str,
) -> bool:
    return (
        account.influence_count >= 1
        and account.affected_work_id == parent_id
        and account.affecting_work_id == terminal.source_work_id
    )


def _retained_positive_parent_history_account_count(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> int:
    """Count terminals carrying any positive parent-bound history account."""

    parent_id = expected_population.parent_id
    count = 0
    for terminal in candidate.source_terminals:
        account = terminal.source_compilation_history_account
        if (
            account is not None
            and type(account) is TimelineCheckedTransitionHistoryInputAccount
            and account.influence_count >= 1
            and account.affected_work_id == parent_id
        ):
            count += 1
    return count


def _positive_retained_parent_history_account_count(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> int:
    """Count retained source-compilation history accounts with positive influence."""

    parent_id = expected_population.parent_id
    count = 0
    for terminal in candidate.source_terminals:
        account = terminal.source_compilation_history_account
        if (
            account is not None
            and type(account) is TimelineCheckedTransitionHistoryInputAccount
            and _parent_history_account_joins_terminal_source(
                account=account,
                terminal=terminal,
                parent_id=parent_id,
            )
        ):
            count += 1
    return count


def _parent_retained_history_account_custody_is_conservable(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> bool:
    """True when every retained history account joins its source terminal."""

    parent_id = expected_population.parent_id
    for terminal in candidate.source_terminals:
        account = terminal.source_compilation_history_account
        if account is None:
            continue
        if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
            return False
        if not _parent_history_account_joins_terminal_source(
            account=account,
            terminal=terminal,
            parent_id=parent_id,
        ):
            return False
    return True


def parent_candidate_complete_nonempty_all_outside(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> bool:
    """Structural eligibility to attempt the Outside arm; not Agreement proof."""

    if type(expected_population) is not FinlandParentSourcePopulation:
        raise TypeError("Outside eligibility requires the exact frozen population")
    if type(candidate) is not FinlandParentCompositionReceivingCandidate:
        raise TypeError("Outside eligibility requires the exact process candidate")
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult

    slots = expected_population.source_slots
    terminals = candidate.source_terminals
    if not slots or len(slots) != len(terminals):
        return False
    # All-Outside clearing drops every Core composition input, so it may only
    # own a population with zero retained source-compilation history accounts.
    # Any retained account (valid, exchanged, malformed, or singleton) stays
    # with its owning profile or a typed refusal.
    if any(terminal.source_compilation_history_account is not None for terminal in terminals):
        return False
    for terminal in terminals:
        rows = terminal.parser_operation_partition_results
        original = terminal.original_process_result
        if (
            type(original) is not FinlandProcessPhaseResult
            or len(rows) != 1
            or type(rows[0]) is not ParserOperationOutsideFamilyAgreement
            or not _same_typed_occurrence_refs(rows, original.parser_operation_partition_results)
            or terminal.checked_wave_evidence is not None
            or terminal.expected_source_wave is not None
            or terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
        ):
            return False
    return True


def parent_candidate_outside_ordinary_composition_eligible(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> bool:
    """Structural eligibility for the Outside-ordinary multi-account arm."""

    all_outside = parent_candidate_complete_nonempty_all_outside(
        expected_population=expected_population,
        candidate=candidate,
    )
    positive_retained_accounts = _positive_retained_parent_history_account_count(
        expected_population=expected_population,
        candidate=candidate,
    )
    if all_outside and positive_retained_accounts < 2:
        return False
    if any(
        residual.blocking
        for residual in expected_population.selection_residuals
    ):
        return False
    if type(expected_population) is not FinlandParentSourcePopulation:
        raise TypeError("Outside-ordinary eligibility requires the exact frozen population")
    if type(candidate) is not FinlandParentCompositionReceivingCandidate:
        raise TypeError("Outside-ordinary eligibility requires the exact process candidate")
    slots = expected_population.source_slots
    terminals = candidate.source_terminals
    if len(slots) < 2 or len(slots) != len(terminals):
        return False
    influence_only_unresolved = 0
    retained_positive_accounts = 0
    for slot, terminal in zip(slots, terminals, strict=False):
        if (
            terminal.checked_wave_evidence is not None
            or terminal.expected_source_wave is not None
            or terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
        ):
            return False
        account = terminal.source_compilation_history_account
        has_positive_account = (
            account is not None
            and type(account) is TimelineCheckedTransitionHistoryInputAccount
            and account.influence_count >= 1
            and account.affected_work_id == expected_population.parent_id
            and account.affecting_work_id == terminal.source_work_id
        )
        if terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED:
            if not _finland_parent_influence_only_source_negative_is_proven(
                terminal,
                expected_population=expected_population,
                parent_slot=slot,
            ):
                return False
            if not has_positive_account:
                return False
            influence_only_unresolved += 1
            retained_positive_accounts += 1
        elif has_positive_account:
            retained_positive_accounts += 1
        elif account is not None:
            return False
    if retained_positive_accounts < 2:
        return False
    if influence_only_unresolved > 1:
        return False
    return _parent_outside_ordinary_per_source_outside_proofs_hold(
        expected_population=expected_population,
        candidate=candidate,
    )


def _parent_outside_ordinary_per_source_outside_proofs_hold(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> bool:
    """Require Outside-family partition proof for each ordinary source terminal."""

    findings: list[FinlandParentReceivingFinding] = []
    slots = expected_population.source_slots
    terminals = candidate.source_terminals
    for index, (slot, terminal) in enumerate(zip(slots, terminals, strict=False)):
        if terminal.terminal_kind in {
            FinlandParentSourceTerminalKind.ORDINARY,
            FinlandParentSourceTerminalKind.ZERO_OUTPUT,
        }:
            _check_parent_outside_source_proofs(
                index=index,
                slot=slot,
                terminal=terminal,
                expected_population=expected_population,
                findings=findings,
            )
        elif terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED:
            if not _finland_parent_influence_only_source_negative_is_proven(
                terminal,
                expected_population=expected_population,
                parent_slot=slot,
            ):
                return False
    return not findings


def _check_parent_outside_ordinary_retained_accounts(
    *,
    expected_population: FinlandParentSourcePopulation,
    terminals: tuple[FinlandParentSourceProcessTerminal, ...],
    findings: list[FinlandParentReceivingFinding],
) -> None:
    slots = expected_population.source_slots
    influence_only_unresolved = 0
    for index, (slot, terminal) in enumerate(zip(slots, terminals, strict=False)):
        path = f"source_terminals[{index}].source_compilation_history_account"
        account = terminal.source_compilation_history_account
        if terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED:
            if not _finland_parent_influence_only_source_negative_is_proven(
                terminal,
                expected_population=expected_population,
                parent_slot=slot,
            ):
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
                    f"source_terminals[{index}].terminal_kind",
                    "Outside-ordinary arm requires a separately proved influence-only unresolved source",
                )
                continue
        if account is None:
            if terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED:
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                    path,
                    "influence-only unresolved source must retain a positive history account",
                )
            continue
        if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                path,
                "retained account must be an exact checked-transition history input account",
            )
            continue
        if account.influence_count < 1:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                path,
                "retained account requires positive influence when present",
            )
        if account.affected_work_id != expected_population.parent_id:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.affected_work_id",
                "retained account does not join the parent affected work",
            )
        if account.affecting_work_id != terminal.source_work_id:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.affecting_work_id",
                "retained account does not join its source terminal work id",
            )
        if _finland_parent_influence_only_source_negative_is_proven(
            terminal,
            expected_population=expected_population,
            parent_slot=slot,
        ):
            influence_only_unresolved += 1
    if influence_only_unresolved > 1:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
            "source_terminals.influence_only_unresolved_source",
            "Outside-ordinary arm admits at most one influence-only unresolved source",
        )


def check_finland_parent_outside_ordinary_composition_receiving(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None,
) -> FinlandParentOutsideOrdinaryCompositionCheckResult:
    """Check multi-source Outside-ordinary intake with conserved history accounts."""

    if type(expected_population) is not FinlandParentSourcePopulation:
        raise TypeError("Outside-ordinary receiver requires the exact pre-outcome population")
    if type(candidate) is not FinlandParentCompositionReceivingCandidate:
        raise TypeError("Outside-ordinary receiver requires the exact returned candidate")
    if prepared_input_relation is not None and type(
        prepared_input_relation
    ) is not TimelineParentCompilerInputRelation:
        raise TypeError("Outside-ordinary receiver requires exact prepared-input proposal")
    findings: list[FinlandParentReceivingFinding] = []
    if any(
        residual.blocking
        for residual in expected_population.selection_residuals
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
            "source_slots.selection_residuals",
            "Outside-ordinary arm refuses parent populations with blocking source-selection residuals",
        )
    if not parent_candidate_outside_ordinary_composition_eligible(
        expected_population=expected_population,
        candidate=candidate,
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
            "source_slots",
            "candidate is outside the bounded Outside-ordinary population shape",
        )
    _check_parent_population_and_initial_state(
        expected_population=expected_population,
        candidate=candidate,
        findings=findings,
    )
    slots = expected_population.source_slots
    terminals = candidate.source_terminals
    previous_state = candidate.pre_process_state
    previous_revision = candidate.pre_process_revision
    for index, (slot, terminal) in enumerate(zip(slots, terminals, strict=False)):
        if terminal.checked_wave_evidence is not None or terminal.expected_source_wave is not None:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.OUTSIDE_CHECKED_PARTICIPATION,
                f"source_terminals[{index}].checked_wave_evidence",
                "Outside-ordinary arm cannot retain checked-wave participation",
            )
        _check_parent_source_input_chain(
            index=index,
            slot=slot,
            terminal=terminal,
            expected_population=expected_population,
            previous_state=previous_state,
            previous_revision=previous_revision,
            findings=findings,
        )
        if terminal.terminal_kind in {
            FinlandParentSourceTerminalKind.ORDINARY,
            FinlandParentSourceTerminalKind.ZERO_OUTPUT,
        }:
            _check_parent_outside_source_proofs(
                index=index,
                slot=slot,
                terminal=terminal,
                expected_population=expected_population,
                findings=findings,
            )
        _check_parent_source_return_and_process_body(
            index=index,
            terminal=terminal,
            findings=findings,
        )
        if terminal.returned_state is not None and terminal.returned_revision is not None:
            previous_state = terminal.returned_state
            previous_revision = terminal.returned_revision
    _check_parent_outside_ordinary_retained_accounts(
        expected_population=expected_population,
        terminals=terminals,
        findings=findings,
    )
    _check_parent_compiler_input_relation(
        expected_population=expected_population,
        terminals=terminals,
        prepared_input_relation=prepared_input_relation,
        findings=findings,
    )
    _check_parent_finalization(
        expected_population=expected_population,
        candidate=candidate,
        previous_state=previous_state,
        previous_revision=previous_revision,
        findings=findings,
    )
    if not findings and prepared_input_relation is not None:
        return FinlandParentOutsideOrdinaryCompositionAgreement(
            expected_population=expected_population,
            candidate=candidate,
            prepared_input_relation=prepared_input_relation,
        )
    return FinlandParentOutsideOrdinaryCompositionDisagreement(
        expected_population=expected_population,
        candidate=candidate,
        findings=tuple(findings),
        prepared_input_relation=prepared_input_relation,
    )


def _append_parent_receiving_finding(
    findings: list[FinlandParentReceivingFinding],
    code: FinlandParentReceivingFindingCode,
    path: str,
    detail: str,
) -> None:
    findings.append(
        FinlandParentReceivingFinding(code=code, path=path, detail=detail[:400])
    )


def _check_parent_population_and_initial_state(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    slots = expected_population.source_slots
    terminals = candidate.source_terminals
    if len(slots) != len(terminals):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.POPULATION_CARDINALITY,
            "source_terminals",
            "returned process terminal count differs from the frozen selected plan",
        )
    selected_ids = tuple(slot.source_work_id for slot in slots)
    terminal_ids = tuple(terminal.source_work_id for terminal in terminals)
    if selected_ids != terminal_ids:
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            "source_terminals.source_work_id",
            "returned process source order or multiplicity differs from the frozen plan",
        )
    if len(selected_ids) != len(set(selected_ids)):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            "source_slots.source_work_id",
            "the frozen plan contains duplicate source identities",
        )
    # Empty checked custody is allowed: ordinary parent population may retain
    # only process terminals with neither caller request nor checked waves.
    # Producer-owned eligibility may install checked waves without a caller
    # source-formula request. Request presence remains non-authorizing custody.

    if (
        not candidate.pre_process_state.same_canonical_tree(
            expected_population.initial_state
        )
        or candidate.pre_process_revision != expected_population.initial_revision
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            "pre_process_state",
            "pre-loop installation differs from the frozen initial parent state",
        )



def _finland_parent_influence_only_source_negative_is_proven(
    terminal: FinlandParentSourceProcessTerminal,
    *,
    expected_population: FinlandParentSourcePopulation,
    parent_slot: FinlandParentSourcePlanSlot,
) -> bool:
    """Prove FI influence-only source-negative custody without a checked wave.

    Absence of a process-evidence row is not enough: original custody
    populations must still join the frozen source/work selection, retained
    partition outputs must match a fresh reconstruction, provenance must bind
    to an independent reconstruction of acquired bytes, denominator/receiving/
    eligibility bodies, unit-row membership/weights/terminals/overflows, and
    any retained construction body must recompute before that binding. Empty
    partition/construction populations alone are not typed absence evidence.
    """

    if type(terminal) is not FinlandParentSourceProcessTerminal:
        return False
    if type(parent_slot) is not FinlandParentSourcePlanSlot:
        return False
    if parent_slot.source_work_id != terminal.source_work_id:
        return False
    if parent_slot.source_parent_id != expected_population.parent_id:
        return False
    if terminal.terminal_kind is not FinlandParentSourceTerminalKind.UNRESOLVED:
        return False
    account = terminal.source_compilation_history_account
    if (
        account is None
        or type(account) is not TimelineCheckedTransitionHistoryInputAccount
        or account.influence_count < 1
        or account.source_compilation_provenance is None
        or account.affected_work_id != expected_population.parent_id
        or account.affecting_work_id != terminal.source_work_id
    ):
        return False
    if (
        terminal.expected_source_wave is not None
        or terminal.checked_wave_evidence is not None
        or terminal.process_evidence is not None
    ):
        return False
    if terminal.returned_state is None or terminal.returned_revision is None:
        return False
    if (
        not terminal.returned_state.same_canonical_tree(terminal.input_state)
        or terminal.returned_revision != terminal.input_revision
    ):
        return False
    if any(
        (
            terminal.operations,
            terminal.mutation_events,
            terminal.write_audits,
            terminal.write_receipts,
            terminal.temporal_events,
            terminal.migration_events,
        )
    ):
        return False
    # Observer request/occurrence rows remain non-authorizing custody; the
    # original-custody join admits them only when they match the frozen slot.
    # Failed original-custody admission must block regardless of whether a
    # process-evidence row was present to clear.
    from lawvm.finland.replay_pipeline import (
        _influence_only_original_custody_populations_join,
    )

    return _influence_only_original_custody_populations_join(
        parser_operation_partition_results=terminal.parser_operation_partition_results,
        source_formula_construction_accounts=(
            terminal.source_formula_construction_accounts
        ),
        source_formula_occurrence_results=terminal.source_formula_occurrence_results,
        original_process_result=terminal.original_process_result,
        parent_slot=parent_slot,
        base_state=expected_population.initial_state,
        input_state=terminal.input_state,
        input_revision=terminal.input_revision,
        producer_capture=expected_population.normalization_capture_for(parent_slot),
        source_compilation_history_account=account,
    )


def _check_parent_source_input_chain(
    *,
    index: int,
    slot: FinlandParentSourcePlanSlot,
    terminal: FinlandParentSourceProcessTerminal,
    expected_population: FinlandParentSourcePopulation,
    previous_state: ImmutableIRStateSnapshot,
    previous_revision: int,
    findings: list[FinlandParentReceivingFinding],
) -> bool:
    path = f"source_terminals[{index}]"
    if terminal.order_index != slot.order_index:
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            f"{path}.order_index",
            "returned terminal order differs from the frozen source slot",
        )
    if slot.source_parent_id != expected_population.parent_id:
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            f"{path}.source_parent_id",
            "frozen source slot names a different selected parent",
        )
    expected_formula_request_present = slot.source_formula_request is not None
    if (
        terminal.source_formula_request_present
        is not expected_formula_request_present
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.source_formula_request_present",
            "process request presence differs from the frozen exact source request",
        )
    if not terminal.input_state.same_canonical_tree(previous_state) or (
        terminal.input_revision != previous_revision
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.input_state",
            "process input does not join the previous actual returned state",
        )
    influence_only = _finland_parent_influence_only_source_negative_is_proven(
        terminal,
        expected_population=expected_population,
        parent_slot=slot,
    )
    if terminal.terminal_kind in {
        FinlandParentSourceTerminalKind.UNAVAILABLE,
        FinlandParentSourceTerminalKind.REJECTED,
    } or (
        terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
        and not influence_only
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
            f"{path}.terminal_kind",
            f"selected source ended as {terminal.terminal_kind.value}",
        )
    _check_parent_selected_unit_partition(
        index=index,
        slot=slot,
        terminal=terminal,
        expected_population=expected_population,
        findings=findings,
    )
    return expected_formula_request_present


def _check_parent_selected_unit_partition(
    *,
    index: int,
    slot: FinlandParentSourcePlanSlot,
    terminal: FinlandParentSourceProcessTerminal,
    expected_population: FinlandParentSourcePopulation,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    """Receive one source's actual invocation subject and selected unit partition.

    Whether the selected unit must own this source is read from the maintained
    requirement registry for the frozen slot's work pair, a fact fixed before
    execution. Candidate field presence never selects or waives the check. A
    checked maintained source must retain exactly one selected unit partition
    Agreement whose operands recheck through the owning checker, whose handoff
    is the one the actual invocation received, and whose unit product and
    member population are the bodies its checked history consumed. The
    consumed selected compilation account joins the rechecked ready input and
    the occurrence population recomputed from the unit's formula account.
    """

    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        SELECTED_UNIT_PARTITION_RESULT_TYPES,
        FinlandSelectedUnitPartitionAgreement,
        FinlandSelectedUnitPartitionDisagreement,
        check_finland_selected_unit_partition,
    )
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentSourceInvocationSubject,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedCompilerSourceCompilationAccount,
        SelectedSourceCompilationOutcome,
        complete_occurrence_population_from_formula_occurrence_account,
        validate_selected_compiler_source_compilation_account,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )

    path = f"source_terminals[{index}]"

    def refuse(code: FinlandParentReceivingFindingCode, subject: str, detail: str) -> None:
        _append_parent_receiving_finding(findings, code, f"{path}.{subject}", detail)

    unit_code = FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION
    invocation_code = FinlandParentReceivingFindingCode.INVOCATION_SUBJECT
    requirement_set = maintained_selected_family_requirement_set(
        amendment_id=slot.source_work_id,
        parent_id=expected_population.parent_id,
    )
    entered_process = (
        terminal.terminal_kind is not FinlandParentSourceTerminalKind.UNAVAILABLE
    )
    invocation = terminal.invocation_subject
    if invocation is None:
        # Every planned slot that entered the process captured its actual
        # invocation subject before the call; a terminal cannot omit it.
        if entered_process:
            refuse(
                invocation_code,
                "invocation_subject",
                "source entered the process without its captured invocation subject",
            )
    elif type(invocation) is not FinlandParentSourceInvocationSubject:
        refuse(invocation_code, "invocation_subject", "invocation subject is not exact")
        invocation = None
    else:
        if invocation.source_slot is not slot:
            refuse(
                invocation_code,
                "invocation_subject.source_slot",
                "actual invocation did not receive this frozen source slot",
            )
        if (
            invocation.amendment_id != slot.source_work_id
            or invocation.parent_id != expected_population.parent_id
            or invocation.replay_mode != expected_population.replay_mode
        ):
            refuse(
                invocation_code,
                "invocation_subject.request",
                "actual invocation work pair or replay mode differs from the frozen population",
            )
        if invocation.input_revision != terminal.input_revision or not (
            invocation.input_state.same_canonical_tree(terminal.input_state)
        ):
            refuse(
                invocation_code,
                "invocation_subject.input_state",
                "actual invocation input differs from the terminal's retained input",
            )
        handoff = invocation.compiler_source_handoff
        if requirement_set is None:
            if handoff is not None:
                refuse(
                    invocation_code,
                    "invocation_subject.compiler_source_handoff",
                    "unmaintained source invocation received a selected-family handoff",
                )
        elif (
            type(handoff) is not FinlandSelectedFamilyProcessHandoffBundle
            or handoff.selection_computation.requirement_set != requirement_set
        ):
            refuse(
                invocation_code,
                "invocation_subject.compiler_source_handoff",
                "maintained source invocation did not receive its maintained handoff bundle",
            )

    rows = terminal.parser_operation_partition_results
    selected_rows = tuple(
        row for row in rows if type(row) in SELECTED_UNIT_PARTITION_RESULT_TYPES
    )
    if requirement_set is None:
        if selected_rows:
            refuse(
                unit_code,
                "parser_operation_partition_results",
                "selected unit partition retained for a slot with no maintained requirement",
            )
        return
    if terminal.terminal_kind is not FinlandParentSourceTerminalKind.CHECKED:
        # The registry, not the candidate's terminal kind, fixes the
        # obligation: no influence-only or ordinary disposition waives it.
        refuse(
            unit_code,
            "terminal_kind",
            "maintained selected-family source returned without checked participation",
        )
        return
    if len(rows) != 1 or type(rows[0]) is not FinlandSelectedUnitPartitionAgreement:
        refuse(
            unit_code,
            "parser_operation_partition_results",
            "checked maintained source requires exactly one selected unit partition Agreement",
        )
        return
    agreement = rows[0]
    original = terminal.original_process_result
    if type(original) is not FinlandProcessPhaseResult:
        refuse(
            unit_code,
            "original_process_result",
            "selected unit partition requires the exact original FI process return",
        )
        return
    if (
        len(original.parser_operation_partition_results) != 1
        or original.parser_operation_partition_results[0] is not agreement
    ):
        refuse(
            unit_code,
            "parser_operation_partition_results[0]",
            "selected unit partition is not the original process partition row",
        )
    if len(original.parent_source_slots) != 1 or original.parent_source_slots[0] is not slot:
        refuse(
            unit_code,
            "original_process_result.parent_source_slots",
            "original process return does not retain this frozen source slot",
        )
    inputs = agreement.inputs
    if (
        inputs.amendment_id != slot.source_work_id
        or inputs.parent_id != expected_population.parent_id
    ):
        refuse(
            unit_code,
            "parser_operation_partition_results[0].inputs",
            "selected unit partition names a foreign work pair",
        )
    if invocation is None or inputs.handoff_bundle is not invocation.compiler_source_handoff:
        refuse(
            unit_code,
            "parser_operation_partition_results[0].inputs.handoff_bundle",
            "selected unit partition handoff is not the actual invocation handoff",
        )
    fresh = check_finland_selected_unit_partition(inputs)
    if type(fresh) is FinlandSelectedUnitPartitionDisagreement:
        refuse(
            unit_code,
            "parser_operation_partition_results[0]",
            "selected unit partition does not recheck: " + ",".join(fresh.violations),
        )
        return
    unit_value = inputs.unit_value
    checked = terminal.checked_wave_evidence
    if checked is None or unit_value is None:
        refuse(
            unit_code,
            "checked_wave_evidence",
            "checked maintained source has no checked history for its unit product",
        )
    else:
        bodies = checked.ingress.transition_bodies
        if (
            checked.ingress.checked_handoff.account is not unit_value.compiled_product
            or bodies is None
            or bodies.member_effect_population is not unit_value.member_population
        ):
            refuse(
                unit_code,
                "checked_wave_evidence.ingress",
                "checked history did not consume the selected unit product and members",
            )
    accounts = original.selected_compiler_source_compilation_accounts
    account = accounts[0] if len(accounts) == 1 else None
    if type(account) is not SelectedCompilerSourceCompilationAccount:
        refuse(
            unit_code,
            "selected_compiler_source_compilation_accounts",
            "checked maintained source requires exactly one selected compilation account",
        )
        return
    try:
        validate_selected_compiler_source_compilation_account(account)
    except ValueError:
        refuse(
            unit_code,
            "selected_compiler_source_compilation_accounts[0]",
            "selected compilation account does not recompute its own roots",
        )
    read_account = inputs.handoff_bundle.staged_admission.input_computation.read_account
    selected_input = inputs.ready.selected_input
    if (
        account.outcome is not SelectedSourceCompilationOutcome.CONSUMED
        or account.occurrence_population_kind != "complete"
        or account.selected_amendment_id != slot.source_work_id
        or account.parent_id != expected_population.parent_id
        or account.read_account_root != read_account.account_root
        or account.read_account_root != selected_input.read_account_root
        or account.input_root != selected_input.input_root
        or selected_input.effective_policy_fingerprint is None
        or account.effective_policy_fingerprint
        != selected_input.effective_policy_fingerprint
    ):
        refuse(
            unit_code,
            "selected_compiler_source_compilation_accounts[0]",
            "selected compilation account is not the complete consumed read of this handoff",
        )
    # The consumed population is recomputed from the formula account the
    # rechecked unit consumed; the account's own roots are not that proof.
    formula_account = inputs.closed_evidence.formula_account
    try:
        consumed = (
            None
            if formula_account is None
            else complete_occurrence_population_from_formula_occurrence_account(
                formula_account
            )
        )
    except (TypeError, ValueError):
        consumed = None
    if (
        consumed is None
        or account.occurrence_ids != consumed.occurrence_ids
        or account.occurrence_count != len(consumed.occurrence_ids)
        or account.occurrence_population_root != consumed.population_root
        or account.occurrence_owner_commitment_root != consumed.owner_commitment_root
    ):
        refuse(
            unit_code,
            "selected_compiler_source_compilation_accounts[0].occurrence_population_root",
            "consumed occurrence population is not the rechecked unit's formula occurrence",
        )


def _check_parent_source_return_and_process_body(
    *,
    index: int,
    terminal: FinlandParentSourceProcessTerminal,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    path = f"source_terminals[{index}]"
    if terminal.returned_state is None or terminal.returned_revision is None:
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
            f"{path}.returned_state",
            "selected source has no actual returned parent state",
        )
    else:
        unchanged_body = terminal.returned_state.same_canonical_tree(
            terminal.input_state
        )
        unchanged_revision = terminal.returned_revision == terminal.input_revision
        has_observed_output = any(
            (
                terminal.operations,
                terminal.mutation_events,
                terminal.write_audits,
                terminal.write_receipts,
                terminal.temporal_events,
                terminal.migration_events,
            )
        )
        observed_zero_output = (
            unchanged_body and unchanged_revision and not has_observed_output
        )
        if (
            terminal.terminal_kind is FinlandParentSourceTerminalKind.ZERO_OUTPUT
            and not observed_zero_output
        ) or (
            terminal.terminal_kind is FinlandParentSourceTerminalKind.ORDINARY
            and observed_zero_output
        ):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.terminal_kind",
                "ordinary versus zero-output terminal does not match the retained full-body, revision, and output receipts",
            )
        process_evidence = terminal.process_evidence
        if process_evidence is not None and (
            not process_evidence.initial_state.same_canonical_tree(
                terminal.input_state
            )
            or not process_evidence.returned_state.same_canonical_tree(
                terminal.returned_state
            )
            or process_evidence.returned_revision != terminal.returned_revision
        ):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.process_evidence",
                "full process-owned body or revision differs from the parent terminal",
            )


def _check_parent_compiler_input_relation(
    *,
    expected_population: FinlandParentSourcePopulation,
    terminals: tuple[FinlandParentSourceProcessTerminal, ...],
    prepared_input_relation: TimelineParentCompilerInputRelation | None,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    if prepared_input_relation is None:
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.ORDINARY_PROOF_ABSENT,
            "ordinary_refinement",
            "no independently checked compiler-input relation was supplied",
        )
    else:
        relation = prepared_input_relation
        process_operations = tuple(
            operation
            for terminal in terminals
            for operation in terminal.operations
        )
        process_temporal_events = tuple(
            (terminal_index, event_index, event)
            for terminal_index, terminal in enumerate(terminals)
            for event_index, event in enumerate(terminal.temporal_events)
        )
        process_migrations = tuple(
            (terminal_index, event_index, event)
            for terminal_index, terminal in enumerate(terminals)
            for event_index, event in enumerate(terminal.migration_events)
        )
        if (
            relation.source_operations != process_operations
            or relation.operations_before_preparation != process_operations
        ):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.source_operations",
                "source/apply outputs do not join the exact ordered operation input population",
            )
        expected_operation_sources = tuple(
            (terminal_index, operation_index, operation)
            for terminal_index, terminal in enumerate(terminals)
            for operation_index, operation in enumerate(terminal.operations)
        )
        actual_operation_sources = tuple(
            (
                row.source_terminal_index,
                row.source_occurrence_index,
                row.source_operation,
            )
            for row in relation.operation_occurrences
        )
        if actual_operation_sources != expected_operation_sources:
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.operation_occurrences",
                "operation occurrence rows omit, duplicate, reorder, or change a process output",
            )
        expected_prepared_index = 0
        for row_index, row in enumerate(relation.operation_occurrences):
            if row.disposition is TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED:
                if (
                    row.prepared_occurrence_index != expected_prepared_index
                    or row.prepared_operation != row.source_operation
                ):
                    _append_parent_receiving_finding(findings,
                        FinlandParentReceivingFindingCode.COMPILER_INPUT_PREPARATION,
                        f"prepared_input_relation.operation_occurrences[{row_index}]",
                        "ordinary operation forwarding is not an exact ordered full-value match",
                    )
                expected_prepared_index += 1
            elif (
                row.disposition
                is TimelineParentInputOccurrenceDisposition.PREPARED_BY_NAMED_RULE
            ):
                from lawvm.finland.parent_compiler_preparation import (
                    parent_named_preparation_predicate_for_rule,
                )

                predicate = parent_named_preparation_predicate_for_rule(row.rule_id)
                if (
                    row.prepared_occurrence_index != expected_prepared_index
                    or row.prepared_operation is None
                    or predicate is None
                    or not predicate(
                        source_operation=row.source_operation,
                        prepared_operation=row.prepared_operation,
                    )
                ):
                    _append_parent_receiving_finding(findings,
                        FinlandParentReceivingFindingCode.COMPILER_INPUT_PREPARATION,
                        f"prepared_input_relation.operation_occurrences[{row_index}]",
                        "named parent-compiler preparation row is not the exact rule output",
                    )
                expected_prepared_index += 1
            else:
                _append_parent_receiving_finding(findings,
                    FinlandParentReceivingFindingCode.COMPILER_INPUT_PREPARATION,
                    f"prepared_input_relation.operation_occurrences[{row_index}]",
                    "this finite relation does not qualify filtered or transformed operation rows",
                )
        if tuple(
            row.prepared_operation
            for row in relation.operation_occurrences
            if row.prepared_operation is not None
        ) != relation.prepared_operations:
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.prepared_operations",
                "prepared operation tuple differs from its occurrence rows",
            )

        if relation.temporal_events_before_preparation != tuple(
            row.source_event for row in relation.temporal_event_occurrences
        ) or relation.prepared_temporal_events != tuple(
            row.prepared_event for row in relation.temporal_event_occurrences
        ):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.temporal_event_occurrences",
                "event crosswalk does not retain every direct and prepared occurrence in order",
            )
        actual_event_sources = tuple(
            (row.source_terminal_index, row.source_occurrence_index, row.source_event)
            for row in relation.temporal_event_occurrences
            if row.source_terminal_index is not None
        )
        if actual_event_sources != process_temporal_events:
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.source_temporal_events",
                "process event occurrences are missing, duplicated, reordered, or changed",
            )
        for row_index, row in enumerate(relation.temporal_event_occurrences):
            if (
                row.prepared_occurrence_index != row_index
                or row.disposition
                is not TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
                or row.prepared_event != row.source_event
            ):
                _append_parent_receiving_finding(findings,
                    FinlandParentReceivingFindingCode.COMPILER_INPUT_PREPARATION,
                    f"prepared_input_relation.temporal_event_occurrences[{row_index}]",
                    "event preparation changed, dropped, or reordered a retained input occurrence",
                )

        if relation.migrations_before_preparation != tuple(
            row.source_event for row in relation.migration_occurrences
        ) or relation.prepared_migrations != tuple(
            row.prepared_event for row in relation.migration_occurrences
        ):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.migration_occurrences",
                "migration crosswalk does not retain every direct and prepared occurrence in order",
            )
        actual_migration_sources = tuple(
            (row.source_terminal_index, row.source_occurrence_index, row.source_event)
            for row in relation.migration_occurrences
            if row.source_terminal_index is not None
        )
        if actual_migration_sources != process_migrations:
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP,
                "prepared_input_relation.source_migrations",
                "process migration occurrences are missing, duplicated, reordered, or changed",
            )
        for row_index, row in enumerate(relation.migration_occurrences):
            if (
                row.prepared_occurrence_index != row_index
                or row.disposition
                is not TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
                or row.prepared_event != row.source_event
            ):
                _append_parent_receiving_finding(findings,
                    FinlandParentReceivingFindingCode.COMPILER_INPUT_PREPARATION,
                    f"prepared_input_relation.migration_occurrences[{row_index}]",
                    "migration preparation changed, dropped, or reordered an input occurrence",
                )

        if not relation.base_state.same_canonical_tree(expected_population.initial_state):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_CONTEXT,
                "prepared_input_relation.base_state",
                "the full prepared compiler base differs from the original parent body",
            )
        if (
            relation.authority_context != DEFAULT_ENACTED_CONTEXT
            or relation.authorizations
            or relation.base_date != expected_population.base_date
            or relation.label_normalization_policy_id is not None
        ):
            _append_parent_receiving_finding(findings,
                FinlandParentReceivingFindingCode.COMPILER_CONTEXT,
                "prepared_input_relation.context",
                "the bounded ordinary route does not support changed authority, "
                "authorization, or normalization policy context, or a base date "
                "other than the planned genesis origin's",
            )



def _check_parent_finalization(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    previous_state: ImmutableIRStateSnapshot,
    previous_revision: int,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    finalization = candidate.finalization
    if (
        finalization.replay_mode != expected_population.replay_mode
        or finalization.normalize_replay_text
        != expected_population.normalize_replay_text
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.REPLAY_PROFILE_MISMATCH,
            "finalization.replay_profile",
            "actual finalizer mode or normalization input differs from the frozen replay profile",
        )
    expected_finalizer_input = previous_state
    expected_finalizer_revision = previous_revision
    if (
        not finalization.before_state.same_canonical_tree(expected_finalizer_input)
        or finalization.before_revision != expected_finalizer_revision
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.before_state",
            "actual finalizer input does not join the last parent process return",
        )
    if not finalization.returned_state.same_canonical_tree(finalization.before_state):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.FINALIZATION_BODY_LOSS,
            "finalization.returned_state",
            "actual finalizer changed the complete canonical parent body",
        )
    if (
        not finalization.installed_state.same_canonical_tree(finalization.returned_state)
        or not finalization.raw_parent_return.same_canonical_tree(
            finalization.installed_state
        )
        or finalization.installed_revision != finalization.before_revision + 1
        or finalization.returned_revision != finalization.installed_revision
        or finalization.raw_parent_return_revision != finalization.installed_revision
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.installed_state",
            "actual finalizer result, one installation, and raw parent return do not join",
        )
    if (
        finalization.operations_before != finalization.operations_after
        or finalization.temporal_events_before != finalization.temporal_events_after
        or finalization.migration_events_before != finalization.migration_events_after
        or finalization.write_receipts_before != finalization.write_receipts_after
        or finalization.mutation_events_before != finalization.mutation_events_after
        or finalization.write_audits_before != finalization.write_audits_after
    ):
        _append_parent_receiving_finding(findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.process_populations",
            "finalizer changed an operation, event, migration, or write-receipt population",
        )



def check_finland_parent_composition_receiving(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None,
) -> (
    FinlandParentCompositionReceivingAgreement
    | FinlandParentCompositionReceivingDisagreement
):
    """Check a real parent's frozen source population and actual finalizer return.

    This receiver consumes only captured bodies and typed process returns. It
    does not call a source parser, process producer, finalizer, replay executor,
    product compiler, or timeline writer. The relation is a proposal over the
    independently retained process bodies and prepared tuples; its presence is
    not proof that any transformation is supported.
    """

    if type(expected_population) is not FinlandParentSourcePopulation:
        raise TypeError("parent receiver requires the exact pre-outcome population")
    if type(candidate) is not FinlandParentCompositionReceivingCandidate:
        raise TypeError("parent receiver requires the exact returned candidate")
    if prepared_input_relation is not None and type(
        prepared_input_relation
    ) is not TimelineParentCompilerInputRelation:
        raise TypeError("parent receiver requires exact prepared-input proposal")
    findings: list[FinlandParentReceivingFinding] = []

    def refuse(
        code: FinlandParentReceivingFindingCode,
        path: str,
        detail: str,
    ) -> None:
        _append_parent_receiving_finding(findings, code, path, detail)

    _check_parent_population_and_initial_state(
        expected_population=expected_population, candidate=candidate, findings=findings,
    )
    slots = expected_population.source_slots
    terminals = candidate.source_terminals
    previous_state = candidate.pre_process_state
    previous_revision = candidate.pre_process_revision
    for index, (slot, terminal) in enumerate(zip(slots, terminals, strict=False)):
        path = f"source_terminals[{index}]"
        expected_formula_request_present = _check_parent_source_input_chain(
            index=index, slot=slot, terminal=terminal,
            expected_population=expected_population,
            previous_state=previous_state, previous_revision=previous_revision,
            findings=findings,
        )
        # Observer request/sink presence is accounting-only: conserve the
        # parser-owned occurrence row and join it to the frozen request. Do not
        # require CHECKED waves or VERIFIED disposition for semantic admission.
        if expected_formula_request_present:
            source_formula_results = terminal.source_formula_occurrence_results
            if not source_formula_results:
                refuse(
                    FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                    f"{path}.source_formula_occurrence_results",
                    "exact source formula request has no retained parser-owned occurrence result",
                )
            elif len(source_formula_results) > 1:
                refuse(
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    f"{path}.source_formula_occurrence_results",
                    "one exact source request returned multiple source formula result rows",
                )
            for result_index, source_formula_result in enumerate(
                source_formula_results
            ):
                if type(source_formula_result) is not FinlandSourceFormulaOccurrenceResult:
                    refuse(
                        FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                        f"{path}.source_formula_occurrence_results[{result_index}]",
                        "source formula result row is not the exact parser-owned carrier",
                    )
                elif source_formula_result.request != slot.source_formula_request:
                    refuse(
                        FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                        f"{path}.source_formula_occurrence_results[{result_index}].request",
                        "parser-owned source formula result differs from the frozen exact request",
                    )
        elif terminal.source_formula_occurrence_results or (
            terminal.source_formula_occurrence_result is not None
        ):
            refuse(
                FinlandParentReceivingFindingCode.POPULATION_ORDER,
                f"{path}.source_formula_occurrence_result",
                "source formula result has no predeclared exact source request",
            )
        if terminal.checked_wave_evidence is not None:
            checked = terminal.checked_wave_evidence
            if (
                checked.expected_source_wave != terminal.expected_source_wave
                or checked.expected_source_wave.affecting_work_id
                != slot.source_work_id
                or checked.expected_source_wave.affected_work_id
                != expected_population.parent_id
            ):
                refuse(
                    FinlandParentReceivingFindingCode.CHECKED_WAVE_DISAGREEMENT,
                    f"{path}.checked_wave_evidence",
                    "checked process return does not join the exact frozen source slot",
                )
            per_wave = check_finland_checked_transition_history_ingress(
                ingress=checked.ingress,
                account=checked.account,
                expected_source_wave=terminal.expected_source_wave,
                proposed_wave_evidence=checked.wave_evidence,
            )
            if type(per_wave) is not FinlandCheckedTransitionHistoryIngressAgreement:
                refuse(
                    FinlandParentReceivingFindingCode.CHECKED_WAVE_DISAGREEMENT,
                    f"{path}.checked_wave_evidence",
                    f"original per-wave receiver refused: {per_wave.code.value}:{per_wave.path}",
                )

        _check_parent_source_return_and_process_body(
            index=index, terminal=terminal, findings=findings,
        )
        if terminal.returned_state is not None and terminal.returned_revision is not None:
            previous_state = terminal.returned_state
            previous_revision = terminal.returned_revision

    _check_parent_compiler_input_relation(
        expected_population=expected_population, terminals=terminals,
        prepared_input_relation=prepared_input_relation, findings=findings,
    )
    _check_parent_finalization(
        expected_population=expected_population, candidate=candidate,
        previous_state=previous_state, previous_revision=previous_revision,
        findings=findings,
    )
    if not findings and prepared_input_relation is not None:
        return FinlandParentCompositionReceivingAgreement(
            expected_population=expected_population,
            candidate=candidate,
            prepared_input_relation=prepared_input_relation,
        )
    return FinlandParentCompositionReceivingDisagreement(
        expected_population=expected_population,
        candidate=candidate,
        findings=tuple(findings),
        prepared_input_relation=prepared_input_relation,
    )


def _check_parent_outside_source_proofs(
    *,
    index: int,
    slot: FinlandParentSourcePlanSlot,
    terminal: FinlandParentSourceProcessTerminal,
    expected_population: FinlandParentSourcePopulation,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    """Recheck retained Outside partition proof; no selected-family conversion."""

    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceResult,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
    )
    from lawvm.finland.parser_operation_partition import (
        is_source_expression_denominator_account,
    )

    path = f"source_terminals[{index}]"
    if terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_CHECKED_PARTICIPATION,
            f"{path}.terminal_kind",
            "Outside arm cannot admit a checked-family process terminal",
        )
    if (
        terminal.checked_wave_evidence is not None
        or terminal.expected_source_wave is not None
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_CHECKED_PARTICIPATION,
            f"{path}.checked_wave_evidence",
            "Outside arm cannot retain checked-wave participation",
        )
    if terminal.terminal_kind not in {
        FinlandParentSourceTerminalKind.ORDINARY,
        FinlandParentSourceTerminalKind.ZERO_OUTPUT,
    }:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
            f"{path}.terminal_kind",
            f"Outside arm refuses unresolved source disposition {terminal.terminal_kind.value}",
        )
    original = terminal.original_process_result
    if type(original) is not FinlandProcessPhaseResult:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            f"{path}.original_process_result",
            "Outside arm requires the exact original FI process returned body",
        )
        return
    original_rows = original.parser_operation_partition_results
    if len(original.parent_source_slots) != 1 or original.parent_source_slots[0] is not slot:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.parent_source_slots",
            "original process return does not retain its exact frozen selection slot",
        )
    rows = terminal.parser_operation_partition_results
    if not _same_typed_occurrence_refs(rows, original_rows):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.parser_operation_partition_results",
            "terminal partition rows do not join the original returned-body occurrences",
        )
        return
    if len(rows) != 1:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            f"{path}.parser_operation_partition_results",
            "Outside arm requires exactly one retained source/process Outside result",
        )
        return
    retained = rows[0]
    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        SELECTED_UNIT_PARTITION_RESULT_TYPES,
    )

    if type(retained) is ParserOperationPartitionAgreement or type(retained) in (
        SELECTED_UNIT_PARTITION_RESULT_TYPES
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_SELECTED_PARTICIPATION,
            f"{path}.parser_operation_partition_results[0]",
            "selected-family partition result cannot use the Outside arm",
        )
        return
    if type(retained) is ParserOperationPartitionDisagreement:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            f"{path}.parser_operation_partition_results[0]",
            "blocked or negative partition Disagreement cannot prove Outside",
        )
        return
    if type(retained) is not ParserOperationOutsideFamilyAgreement:
        raise TypeError(
            "Outside retained partition result is outside the closed result union"
        )
    proof_inputs = retained.evidence.inputs
    if (
        proof_inputs.affecting_work_id != slot.source_work_id
        or proof_inputs.affected_work_id != expected_population.parent_id
        or slot.source_parent_id != expected_population.parent_id
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.affecting_affected_work",
            "Outside proof work pair does not join the frozen source slot and parent",
        )
    denominator = proof_inputs.received_denominator
    if not is_source_expression_denominator_account(denominator):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_MALFORMED_RESULT,
            f"{path}.received_denominator",
            "Outside proof lacks the exact denominator account",
        )
    elif denominator.unit_count <= 0:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_EMPTY_DENOMINATOR,
            f"{path}.received_denominator.unit_count",
            "empty parser denominator is not vacuous all-Outside",
        )
    # TypeError/ValueError from the nested checker remain software faults.
    fresh = recheck_parser_operation_partition(
        retained.evidence,
        base_state=expected_population.initial_state,
        input_state=terminal.input_state,
        input_revision=terminal.input_revision,
        source_slot=slot,
        producer_capture=expected_population.normalization_capture_for(slot),
    )
    if type(fresh) is ParserOperationPartitionAgreement:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_SELECTED_PARTICIPATION,
            f"{path}.parser_operation_partition_results[0]",
            "fresh partition reconstructed a selected-family Agreement",
        )
        return
    if fresh is None or type(fresh) is ParserOperationPartitionDisagreement:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            f"{path}.parser_operation_partition_results[0]",
            "fresh partition Disagreement cannot prove Outside admission",
        )
        return
    if type(fresh) is not ParserOperationOutsideFamilyAgreement:
        raise TypeError(
            "Outside fresh partition result is outside the closed result union"
        )
    if not _same_typed_occurrence_refs(
        fresh.original_operations, retained.original_operations
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.original_operations",
            "Outside recheck changed first-lowering operation custody",
        )
    if not _same_typed_occurrence_refs(
        fresh.normalized_operations, retained.normalized_operations
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.normalized_operations",
            "Outside recheck changed normalized capture custody",
        )
    if fresh.normalized_operation_value_roots != retained.normalized_operation_value_roots:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.normalized_operation_value_roots",
            "Outside recheck changed normalized value-root capture",
        )
    composition_rows = original.composition_process_evidence
    if len(composition_rows) != 1 or terminal.process_evidence is not composition_rows[0]:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            f"{path}.process_evidence",
            "terminal process evidence does not join the original composition member",
        )
    else:
        process_evidence = terminal.process_evidence
        if not _same_typed_occurrence_refs(
            terminal.operations, process_evidence.emitted_operations
        ):
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.operations",
                "terminal operations do not join process-emitted operations by occurrence",
            )
        if not _same_typed_occurrence_refs(
            terminal.temporal_events, original.temporal_events
        ):
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.temporal_events",
                "terminal temporal events do not join the original phase-result events",
            )
        if not _same_typed_occurrence_refs(
            terminal.migration_events, original.migration_events
        ):
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.migration_events",
                "terminal migration events do not join the original phase-result events",
            )
        if process_evidence.rollback is None:
            if not _same_typed_occurrence_refs(
                terminal.mutation_events, process_evidence.attempted_mutation_events
            ):
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    f"{path}.mutation_events",
                    "without rollback, terminal mutations must join process capture boundaries",
                )
            if not _same_typed_occurrence_refs(
                terminal.write_audits, process_evidence.attempted_write_audits
            ):
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    f"{path}.write_audits",
                    "without rollback, terminal write audits must join process capture boundaries",
                )
            if not _same_typed_occurrence_refs(
                terminal.write_receipts, process_evidence.attempted_write_receipts
            ):
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    f"{path}.write_receipts",
                    "without rollback, terminal write receipts must join process capture boundaries",
                )
        else:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.process_evidence.rollback",
                "Outside rollback requires qualified installed-population custody; "
                "attempted writes remain retained but cannot stand in for restored output",
            )
    if terminal.source_formula_construction_accounts:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_SELECTED_PARTICIPATION,
            f"{path}.source_formula_construction_accounts",
            "Outside source has unexpected selected-family construction accounts",
        )
    expected_formula_request_present = slot.source_formula_request is not None
    if expected_formula_request_present:
        source_formula_results = terminal.source_formula_occurrence_results
        if not source_formula_results:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                f"{path}.source_formula_occurrence_results",
                "optional exact source request has no retained occurrence result",
            )
        elif len(source_formula_results) > 1:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                f"{path}.source_formula_occurrence_results",
                "one exact source request returned multiple source formula result rows",
            )
        else:
            source_formula_result = source_formula_results[0]
            if type(source_formula_result) is not FinlandSourceFormulaOccurrenceResult:
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
                    f"{path}.source_formula_occurrence_results[0]",
                    "source formula result row is not the exact parser-owned carrier",
                )
            elif source_formula_result.request != slot.source_formula_request:
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    f"{path}.source_formula_occurrence_results[0].request",
                    "parser-owned source formula result differs from the frozen exact request",
                )
            elif (
                source_formula_result.account.disposition
                is not FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
            ):
                # Genuine all-Outside producers project PROFILE_MISMATCH for a
                # requested occurrence. VERIFIED or other dispositions refuse.
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
                    f"{path}.source_formula_occurrence_results[0].account",
                    "optional Outside request must retain its exact PROFILE_MISMATCH projection",
                )
    elif terminal.source_formula_occurrence_results or (
        terminal.source_formula_occurrence_result is not None
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            f"{path}.source_formula_occurrence_result",
            "source formula result has no predeclared exact source request",
        )


def _check_parent_outside_finalizer_population_join(
    *,
    candidate: FinlandParentCompositionReceivingCandidate,
    findings: list[FinlandParentReceivingFinding],
) -> None:
    """Join concatenated terminal occurrences to both finalizer populations."""

    terminals = candidate.source_terminals
    finalization = candidate.finalization
    concatenated_operations = tuple(
        operation for terminal in terminals for operation in terminal.operations
    )
    concatenated_temporal = tuple(
        event for terminal in terminals for event in terminal.temporal_events
    )
    concatenated_migrations = tuple(
        event for terminal in terminals for event in terminal.migration_events
    )
    concatenated_receipts = tuple(
        receipt for terminal in terminals for receipt in terminal.write_receipts
    )
    concatenated_mutations = tuple(
        event for terminal in terminals for event in terminal.mutation_events
    )
    concatenated_audits = tuple(
        audit for terminal in terminals for audit in terminal.write_audits
    )
    if not _same_typed_occurrence_refs(
        concatenated_operations, finalization.operations_before
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.operations_before",
            "finalizer input operations do not join concatenated terminal populations",
        )
    if not _same_typed_occurrence_refs(
        concatenated_temporal, finalization.temporal_events_before
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.temporal_events_before",
            "finalizer input temporal events do not join concatenated terminal populations",
        )
    if not _same_typed_occurrence_refs(
        concatenated_migrations, finalization.migration_events_before
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.migration_events_before",
            "finalizer input migrations do not join concatenated terminal populations",
        )
    if not _same_typed_occurrence_refs(
        concatenated_receipts, finalization.write_receipts_before
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.write_receipts_before",
            "finalizer input write receipts do not join concatenated terminal populations",
        )
    if not _same_typed_occurrence_refs(
        concatenated_mutations, finalization.mutation_events_before
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.mutation_events_before",
            "finalizer input mutations do not join concatenated terminal populations",
        )
    if not _same_typed_occurrence_refs(
        concatenated_audits, finalization.write_audits_before
    ):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.write_audits_before",
            "finalizer input write audits do not join concatenated terminal populations",
        )
    if not _same_typed_occurrence_refs(concatenated_operations, finalization.operations_after):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.operations_after",
            "finalizer output operations do not retain original terminal occurrences",
        )
    if not _same_typed_occurrence_refs(concatenated_temporal, finalization.temporal_events_after):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.temporal_events_after",
            "finalizer output temporal events do not retain original terminal occurrences",
        )
    if not _same_typed_occurrence_refs(concatenated_migrations, finalization.migration_events_after):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.migration_events_after",
            "finalizer output migrations do not retain original terminal occurrences",
        )
    if not _same_typed_occurrence_refs(concatenated_receipts, finalization.write_receipts_after):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.write_receipts_after",
            "finalizer output receipts do not retain original terminal occurrences",
        )
    if not _same_typed_occurrence_refs(concatenated_mutations, finalization.mutation_events_after):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.mutation_events_after",
            "finalizer output mutations do not retain original terminal occurrences",
        )
    if not _same_typed_occurrence_refs(concatenated_audits, finalization.write_audits_after):
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            "finalization.write_audits_after",
            "finalizer output audits do not retain original terminal occurrences",
        )


def check_finland_parent_outside_composition_receiving(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None,
) -> FinlandParentOutsideCompositionCheckResult:
    """Check complete nonempty all-Outside parent intake for ordinary routing.

    Consumes retained process bodies and the independently accepted source/
    process Outside result. Positive Outside is non-membership routing, not
    mutation certification, and never builds checked-parent Core custody.
    """

    if type(expected_population) is not FinlandParentSourcePopulation:
        raise TypeError("Outside receiver requires the exact pre-outcome population")
    if type(candidate) is not FinlandParentCompositionReceivingCandidate:
        raise TypeError("Outside receiver requires the exact returned candidate")
    if prepared_input_relation is not None and type(
        prepared_input_relation
    ) is not TimelineParentCompilerInputRelation:
        raise TypeError("Outside receiver requires exact prepared-input proposal")
    findings: list[FinlandParentReceivingFinding] = []
    if not expected_population.source_slots:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.OUTSIDE_PROOF_ABSENT,
            "source_slots",
            "zero-source base-only completion is outside this Outside arm",
        )
    retained_positive_accounts = _retained_positive_parent_history_account_count(
        expected_population=expected_population,
        candidate=candidate,
    )
    if retained_positive_accounts >= 1:
        _append_parent_receiving_finding(
            findings,
            FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
            "source_terminals.positive_retained_history_account_count",
            "the all-Outside arm clears Core composition inputs and conserves only account-free populations",
        )
    for index, terminal in enumerate(candidate.source_terminals):
        if terminal.source_compilation_history_account is not None and retained_positive_accounts == 0:
            _append_parent_receiving_finding(
                findings,
                FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
                f"source_terminals[{index}].source_compilation_history_account",
                "the all-Outside arm conserves only account-free populations",
            )
    terminals = candidate.source_terminals
    if not _parent_retained_history_account_custody_is_conservable(
        expected_population=expected_population,
        candidate=candidate,
    ):
        for index, terminal in enumerate(terminals):
            account = terminal.source_compilation_history_account
            if account is None:
                continue
            path = f"source_terminals[{index}].source_compilation_history_account"
            if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    path,
                    "retained account must be an exact checked-transition history input account",
                )
                continue
            if not _parent_history_account_joins_terminal_source(
                account=account,
                terminal=terminal,
                parent_id=expected_population.parent_id,
            ):
                _append_parent_receiving_finding(
                    findings,
                    FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                    f"{path}.affecting_work_id",
                    "retained account does not join its source terminal work id",
                )
    _check_parent_population_and_initial_state(
        expected_population=expected_population,
        candidate=candidate,
        findings=findings,
    )
    slots = expected_population.source_slots
    previous_state = candidate.pre_process_state
    previous_revision = candidate.pre_process_revision
    for index, (slot, terminal) in enumerate(zip(slots, terminals, strict=False)):
        _check_parent_source_input_chain(
            index=index,
            slot=slot,
            terminal=terminal,
            expected_population=expected_population,
            previous_state=previous_state,
            previous_revision=previous_revision,
            findings=findings,
        )
        _check_parent_outside_source_proofs(
            index=index,
            slot=slot,
            terminal=terminal,
            expected_population=expected_population,
            findings=findings,
        )
        _check_parent_source_return_and_process_body(
            index=index,
            terminal=terminal,
            findings=findings,
        )
        if terminal.returned_state is not None and terminal.returned_revision is not None:
            previous_state = terminal.returned_state
            previous_revision = terminal.returned_revision
    _check_parent_compiler_input_relation(
        expected_population=expected_population,
        terminals=terminals,
        prepared_input_relation=prepared_input_relation,
        findings=findings,
    )
    _check_parent_finalization(
        expected_population=expected_population,
        candidate=candidate,
        previous_state=previous_state,
        previous_revision=previous_revision,
        findings=findings,
    )
    _check_parent_outside_finalizer_population_join(
        candidate=candidate,
        findings=findings,
    )
    if not findings and prepared_input_relation is not None:
        return FinlandParentOutsideCompositionAgreement(
            expected_population=expected_population,
            candidate=candidate,
            prepared_input_relation=prepared_input_relation,
        )
    return FinlandParentOutsideCompositionDisagreement(
        expected_population=expected_population,
        candidate=candidate,
        findings=tuple(findings),
        prepared_input_relation=prepared_input_relation,
    )


if TYPE_CHECKING:
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        FinlandSourcePartitionResult,
    )
    from lawvm.finland.ops import (
        ResolvedOp,
    )
    from lawvm.finland.promotion_apply_occurrence import FiLandedPathState
    from lawvm.finland.replay_history_emission import (
        FiAppliedMemberEmissionCapture,
        FiLandedMemberPayloadProjection,
        FiUnassignedSparsePreserveProjection,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiNeutralMemberEmissionBinding:
    """FI-local candidate copy binding from one original capture to a neutral relation."""

    original_capture: "FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture"
    neutral_emission: TimelineParentMemberEmissionRelationVariant

    def __post_init__(self) -> None:
        from lawvm.finland.replay_history_emission import FiAppliedMemberEmissionCapture

        if type(self.original_capture) is FiAppliedMemberEmissionCapture:
            if type(self.neutral_emission) is not TimelineParentMemberEmissionRelation:
                raise TypeError("direct emission binding requires a direct neutral relation")
        elif type(self.original_capture) is FiProjectedSparseMemberEmissionCapture:
            if type(self.neutral_emission) is not TimelineParentProjectedSparseMemberEmissionRelation:
                raise TypeError("projected emission binding requires a projected neutral relation")
        else:
            raise TypeError("emission binding requires an exact original capture variant")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiNeutralSourceCompilationBinding:
    """Same-invocation parser result custody beside its neutral source terminal."""

    original_terminal: FinlandParentSourceProcessTerminal
    original_parser_operation_partition_results: tuple["FinlandSourcePartitionResult", ...]
    neutral_terminal: TimelineParentCompositionProcessTerminal
    original_source_formula_construction_accounts: tuple[FinlandSourceFormulaOccurrenceAccount, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.finland.amendment_source_unit.selected_unit_partition import (
            SOURCE_PARTITION_RESULT_TYPES,
        )

        if type(self.original_terminal) is not FinlandParentSourceProcessTerminal:
            raise TypeError("source binding requires the exact FI source terminal")
        if type(self.original_parser_operation_partition_results) is not tuple or any(
            type(result) not in SOURCE_PARTITION_RESULT_TYPES
            for result in self.original_parser_operation_partition_results
        ):
            raise TypeError("source binding requires exact parser partition results")
        if not is_timeline_parent_process_terminal(self.neutral_terminal):
            raise TypeError("source binding requires the exact neutral terminal")
        if type(self.original_source_formula_construction_accounts) is not tuple or any(
            type(account) is not FinlandSourceFormulaOccurrenceAccount
            for account in self.original_source_formula_construction_accounts
        ):
            raise TypeError("source binding requires exact construction accounts")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FiParentNeutralProjection:
    """FI-only adapter return: neutral custody plus local emission bindings."""

    receiving_input: TimelineParentCompositionReceivingInput
    emission_bindings: tuple[FiNeutralMemberEmissionBinding, ...]
    source_bindings: tuple[FiNeutralSourceCompilationBinding, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.receiving_input) is not TimelineParentCompositionReceivingInput:
            raise TypeError("FI parent projection requires exact neutral receiving input")
        if type(self.emission_bindings) is not tuple or any(
            type(row) is not FiNeutralMemberEmissionBinding for row in self.emission_bindings
        ):
            raise TypeError("FI parent projection requires exact emission bindings")
        if type(self.source_bindings) is not tuple or any(
            type(row) is not FiNeutralSourceCompilationBinding for row in self.source_bindings
        ):
            raise TypeError("FI parent projection requires exact source bindings")


def finland_parent_original_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Live FI predicate against the actual typed ResolvedOp originals.

    Implements the original-profile review closure: empty provenance bags,
    matched-empty scope parity (not N/A), and the exact original
    explicit-chapter ScopeConfidence branch (tag
    chapter_scope_from_explicit_chunk, EXPLICIT_CHUNK/EXPLICIT, matching LO
    carrier and target chapter). Present intent, present clean_negative
    descendant-scope, complete completeness witness, and whole-section
    REPLACE or SORTED_FAMILY INSERT with intent/scope bound to this same
    operation. Explicitly excludes unused move/recovery/text-patch riders.
    Does not infer absence from LO tags or treat capture_supported /
    truncated intent repr as proof.
    """

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        Insert,
        NodeTarget,
        Replace,
    )
    from lawvm.core.insert_order import InsertOrder
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
    )

    if resolved_op is None:
        return False
    if type(resolved_op) is not ResolvedOp:
        return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._stamped_recognizers or resolved_op._from_fallback:
        return False
    if not _fi_member_scope_shape_supported(
        resolved_op,
        allowed_tags=frozenset(
            {
                "chapter_scope_from_explicit_chunk",
                "chapter_scope_from_base_unique_section",
                "chapter_scope_from_base_unique_descendant",
            }
        ),
    ):
        return False
    stored_scope = resolved_op.scope_confidence

    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if stored_scope is None:
        if original_scope is not None:
            return False
    elif type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    if (
        resolved_target is not None
        and any(kind == "chapter" for kind, _label in resolved_target.path)
        and stored_scope is None
    ):
        return False
    if stored_scope is not None:
        intent = resolved_op.intent
        if type(intent) is not Replace and type(intent) is not Insert:
            return False
        if type(intent.target) is not NodeTarget:
            return False
        if resolved_target is None:
            return False
        stored_target_path = tuple(resolved_target.path)
        scope_target_path = _fi_member_target_path_without_part(
            stored_target_path,
            ("chapter", "section"),
        )
        if scope_target_path is None:
            return False
        chapter_label = scope_target_path[0][1]
        if (
            stored_scope.resolved_chapter != chapter_label
            or tuple(intent.target.address.path) != stored_target_path
            or tuple(legal_operation.target.path) != stored_target_path
        ):
            return False

    parity = resolved_op.scope_authority_parity
    if stored_scope is None:
        if not (
            parity.matches is True
            and parity.runtime is None
            and parity.projection is None
            and parity.mismatch_kind is None
            and resolved_op.resolved_scope_confidence is None
        ):
            return False
    elif (
        resolved_op.resolved_scope_confidence
        != normalize_scope_confidence(
            stored_scope,
            resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
        )
        or parity.matches is not True
        or parity.runtime != resolved_op.resolved_scope_confidence
        or parity.projection != resolved_op.resolved_scope_confidence
        or parity.mismatch_kind is not None
    ):
        return False
    if type(resolved_op.intent) not in (Replace, Insert):
        return False
    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or descendant_scope.disposition
        is not SourceDescendantScopeDisposition.CLEAN_NEGATIVE
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if (
        type(witness) is not PayloadCompletenessWitness
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
    ):
        return False
    if not resolved_op.targets_whole_unit("section"):
        return False
    intent = resolved_op.intent
    if type(intent) is not Replace and type(intent) is not Insert:
        return False
    if type(intent.target) is not NodeTarget:
        return False
    if intent.target.address != resolved_target:
        return False
    if intent.target.address != legal_operation.target:
        return False
    if intent.payload != legal_operation.payload:
        return False
    if type(intent.contract) is not ExecutionContract:
        return False
    if intent.contract.placeholder is not None:
        return False
    if intent.contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = intent.contract.occupancy
    if type(intent) is Replace:
        # Finite retained FI ordinary REPLACE contract: primary exactly
        # SUBSTANTIVE; allowed_from exactly SUBSTANTIVE∪TOMBSTONE; result
        # SUBSTANTIVE. Distinct from OccupancyPolicy.same_slot_replace().
        if resolved_op.resolved_action_type != "REPLACE":
            return False
        if legal_operation.action is not StructuralAction.REPLACE:
            return False
        if intent.contract.insert_order is not None:
            return False
        if occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE}):
            return False
        if occupancy.allowed_from != frozenset(
            {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
        ):
            return False
        if occupancy.result is not OccupancyClass.SUBSTANTIVE:
            return False
    elif type(intent) is Insert:
        # Finite retained FI ordinary INSERT contract: sorted-family placement
        # with no anchor. The target must be ABSENT and the insert lands one
        # SUBSTANTIVE whole section; scaffold and tombstone predecessors are the
        # canonical reenact surface.
        if resolved_op.resolved_action_type != "INSERT":
            return False
        if legal_operation.action is not StructuralAction.INSERT:
            return False
        if intent.contract.insert_order is not InsertOrder.SORTED_FAMILY:
            return False
        if intent.anchor is not None:
            return False
        if occupancy.primary_expected_from != frozenset({OccupancyClass.ABSENT}):
            return False
        if occupancy.allowed_from != frozenset(
            {
                OccupancyClass.ABSENT,
                OccupancyClass.SCAFFOLD,
                OccupancyClass.TOMBSTONE,
            }
        ):
            return False
        if occupancy.result is not OccupancyClass.SUBSTANTIVE:
            return False
    else:
        return False
    operation_source = legal_operation.source
    if operation_source is None:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    expected_descendant_target = normalize_section_host_address(resolved_target)
    if descendant_scope.target_address != expected_descendant_target:
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def finland_parent_temporary_section_replace_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Temporary whole-section REPLACE with a source-owned expiry rider.

    The temporary classification is not evaluated here. The source expiry and
    the exact whole-section payload stay on the normalized and emitted
    operations; the ordinary section REPLACE proof is reused after removing
    only the temporary flag.
    """

    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.ops import ResolvedOp

    if resolved_op is None or type(resolved_op) is not ResolvedOp:
        return False
    if not resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    if resolved_op.resolved_action_type != "REPLACE":
        return False
    legal_operation = resolved_op.op.lo
    if legal_operation is None or legal_operation.source is None:
        return False
    source = legal_operation.source
    if not (source.expires or source.expires_original or source.expiry_chain):
        return False
    if legal_operation.action is not StructuralAction.REPLACE:
        return False
    if not resolved_op.targets_whole_unit("section"):
        return False
    return finland_parent_original_member_emission_profile_supported(
        replace(resolved_op, is_temporary=False)
    )


def _fi_exact_scope_recovery_provenance(
    provenance: object,
    recognizer_id: RecognizerId,
) -> bool:
    """Admit exactly one anchored scope recognizer with no extra recovery bits."""

    if type(provenance) is not Recovered:
        return False
    return (
        provenance.surface is RecoverySurface.SCOPE
        and provenance.recognizer_ids == frozenset({recognizer_id})
        and provenance.tier is ConfidenceTier.ANCHORED
        and provenance.coverage == RecognitionCoverage()
        and provenance.from_fallback_provenance is False
    )


def _fi_member_scope_shape_supported(
    resolved_op: "ResolvedOp",
    *,
    allowed_tags: frozenset[str],
) -> bool:
    """Admit one exact member-emission scope shape from a closed tag allowlist."""

    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )

    stored_scope = resolved_op.scope_confidence
    if stored_scope is None:
        return not resolved_op.scope_provenance_tags and resolved_op.provenance is None
    if (
        type(stored_scope) is not ScopeConfidence
        or stored_scope.fallback_reason is not None
        or stored_scope.tag not in allowed_tags
    ):
        return False
    shapes = {
        "chapter_scope_from_explicit_chunk": (
            ScopeResolutionSource.EXPLICIT_CHUNK,
            ScopeResolutionConfidence.EXPLICIT,
            RecognizerId.SCOPE_FROM_EXPLICIT_CHUNK,
        ),
        "chapter_scope_from_base_unique_section": (
            ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
            ScopeResolutionConfidence.INFERRED,
            RecognizerId.CHAPTER_SCOPE_FROM_BASE_UNIQUE_SECTION,
        ),
        "chapter_scope_from_base_unique_descendant": (
            ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
            ScopeResolutionConfidence.INFERRED,
            RecognizerId.CHAPTER_SCOPE_FROM_BASE_UNIQUE_DESCENDANT,
        ),
    }
    expected_source, expected_confidence, recognizer_id = shapes[stored_scope.tag]
    if (
        stored_scope.source is not expected_source
        or stored_scope.confidence is not expected_confidence
        or resolved_op.scope_provenance_tags not in ((), (stored_scope.tag,))
    ):
        return False
    if not resolved_op.scope_provenance_tags:
        return resolved_op.provenance is None
    if resolved_op.scope_provenance_tags != (stored_scope.tag,):
        return False
    if resolved_op.provenance is None:
        # Existing explicit-scope synthetic/source carriers may retain the
        # typed tag without a Recovered wrapper.  Base-derived scope still
        # requires its anchored recognizer proof.
        return stored_scope.tag == "chapter_scope_from_explicit_chunk"
    return _fi_exact_scope_recovery_provenance(resolved_op.provenance, recognizer_id)


def _fi_member_target_path_without_part(
    path: tuple[tuple[str, str], ...],
    expected_kinds: tuple[str, ...],
) -> tuple[tuple[str, str], ...] | None:
    """Validate one member target with an optional leading FI part.

    The part is accepted only as the already-bound first address segment.  The
    caller still compares the complete path on the intent, normalized LO, and
    resolved operation; this helper only removes the optional segment for the
    existing chapter-leading profile checks.
    """

    if len(path) == len(expected_kinds) and tuple(
        kind for kind, _label in path
    ) == expected_kinds:
        return path
    if (
        len(path) == len(expected_kinds) + 1
        and path[0][0] == "part"
        and path[0][1]
        and tuple(kind for kind, _label in path[1:]) == expected_kinds
    ):
        return path[1:]
    return None


def finland_parent_uncovered_section_replace_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Uncovered-body whole-section REPLACE with a base-proved chapter.

    The recovery lane may synthesize the operation from source body text. It is
    admitted only when the immutable base supplies the unique chapter, the
    target is the exact live section, the payload is a complete whole-section
    replacement, and the retained receipt/audit/path evidence is checked by the
    ordinary member-emission relation.
    """

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        NodeTarget,
        Replace,
    )
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.op_provenance import (
        ConfidenceTier,
        RecognitionCoverage,
        RecognizerId,
        Recovered,
        RecoverySurface,
    )
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
    )

    if resolved_op is None or type(resolved_op) is not ResolvedOp:
        return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._from_fallback:
        return False
    if resolved_op._stamped_recognizers != frozenset({RecognizerId.UNCOVERED_BODY}):
        return False
    provenance = resolved_op.provenance
    if (
        type(provenance) is not Recovered
        or provenance.surface is not RecoverySurface.BODY
        or provenance.recognizer_ids != frozenset({RecognizerId.UNCOVERED_BODY})
        or provenance.tier is not ConfidenceTier.HEURISTIC
        or provenance.coverage != RecognitionCoverage()
        or provenance.from_fallback_provenance is not False
    ):
        return False
    stored_scope = resolved_op.scope_confidence
    if (
        type(stored_scope) is not ScopeConfidence
        or stored_scope.tag != "chapter_scope_from_base_unique_section"
        or stored_scope.source is not ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY
        or stored_scope.confidence is not ScopeResolutionConfidence.INFERRED
        or stored_scope.fallback_reason is not None
        or resolved_op.scope_provenance_tags
        not in ((), ("chapter_scope_from_base_unique_section",))
    ):
        return False

    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    intent = resolved_op.intent
    if type(intent) is not Replace or type(intent.target) is not NodeTarget:
        return False
    if resolved_target is None:
        return False
    target_path = tuple(resolved_target.path)
    scope_target_path = _fi_member_target_path_without_part(
        target_path,
        ("chapter", "section"),
    )
    if scope_target_path is None:
        return False
    chapter_label = scope_target_path[0][1]
    if (
        stored_scope.resolved_chapter != chapter_label
        or tuple(intent.target.address.path) != target_path
        or tuple(legal_operation.target.path) != target_path
    ):
        return False
    expected_scope = normalize_scope_confidence(
        stored_scope,
        resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
    )
    parity = resolved_op.scope_authority_parity
    if (
        resolved_op.resolved_scope_confidence != expected_scope
        or parity.matches is not True
        or parity.runtime != expected_scope
        or parity.projection != expected_scope
        or parity.mismatch_kind is not None
    ):
        return False

    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or descendant_scope.disposition
        not in (
            SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
            SourceDescendantScopeDisposition.MATCHED,
        )
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if (
        type(witness) is not PayloadCompletenessWitness
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or "uncovered_whole_section_replace" not in witness.reasons
    ):
        return False
    if resolved_op.resolved_action_type != "REPLACE":
        return False
    if legal_operation.action is not StructuralAction.REPLACE:
        return False
    if not resolved_op.targets_whole_unit("section"):
        return False
    if intent.target.address != resolved_target or legal_operation.target != resolved_target:
        return False
    if intent.payload != legal_operation.payload:
        return False
    contract = intent.contract
    if type(contract) is not ExecutionContract:
        return False
    if contract.placeholder is not None or contract.insert_order is not None:
        return False
    if contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = contract.occupancy
    if (
        occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE})
        or occupancy.allowed_from
        != frozenset(
            {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
        )
        or occupancy.result is not OccupancyClass.SUBSTANTIVE
    ):
        return False
    operation_source = legal_operation.source
    if operation_source is None:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    if descendant_scope.target_address != normalize_section_host_address(
        resolved_target
    ):
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def finland_parent_original_subsection_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Sibling closure for whole-subsection REPLACE/INSERT member emission.

    Same discipline as ``finland_parent_original_member_emission_profile_supported``,
    but requires a chapter/section/subsection target path and
    ``targets_whole_unit("subsection")``.
    """

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        Insert,
        NodeTarget,
        Replace,
    )
    from lawvm.core.insert_order import InsertOrder
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
    )

    if resolved_op is None:
        return False
    if type(resolved_op) is not ResolvedOp:
        return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._stamped_recognizers or resolved_op._from_fallback:
        return False
    allowed_scope_tags = {
        "chapter_scope_from_explicit_chunk",
        "chapter_scope_from_base_unique_descendant",
    }
    # A section-host proof is the existing scope owner's admission for a new
    # subsection. Keep it narrow to INSERT until a separate subsection
    # REPLACE source witness qualifies that variation.
    if type(resolved_op.intent) is Insert:
        allowed_scope_tags.add("chapter_scope_from_base_unique_section")
    if not _fi_member_scope_shape_supported(
        resolved_op,
        allowed_tags=frozenset(allowed_scope_tags),
    ):
        return False
    stored_scope = resolved_op.scope_confidence

    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if stored_scope is None:
        if original_scope is not None:
            return False
    elif type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    if (
        resolved_target is not None
        and any(kind == "chapter" for kind, _label in resolved_target.path)
        and stored_scope is None
    ):
        return False
    if stored_scope is not None:
        intent = resolved_op.intent
        if (
            type(intent) is not Replace
            and type(intent) is not Insert
        ) or type(intent.target) is not NodeTarget:
            return False
        if resolved_target is None:
            return False
        stored_target_path = tuple(resolved_target.path)
        scope_target_path = _fi_member_target_path_without_part(
            stored_target_path,
            ("chapter", "section", "subsection"),
        )
        if scope_target_path is None:
            return False
        chapter_label = scope_target_path[0][1]
        if (
            stored_scope.resolved_chapter != chapter_label
            or tuple(intent.target.address.path) != stored_target_path
            or tuple(legal_operation.target.path) != stored_target_path
        ):
            return False

    parity = resolved_op.scope_authority_parity
    if stored_scope is None:
        if not (
            parity.matches is True
            and parity.runtime is None
            and parity.projection is None
            and parity.mismatch_kind is None
            and resolved_op.resolved_scope_confidence is None
        ):
            return False
    elif (
        resolved_op.resolved_scope_confidence
        != normalize_scope_confidence(
            stored_scope,
            resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
        )
        or parity.matches is not True
        or parity.runtime != resolved_op.resolved_scope_confidence
        or parity.projection != resolved_op.resolved_scope_confidence
        or parity.mismatch_kind is not None
    ):
        return False
    intent = resolved_op.intent
    if type(intent) is not Replace and type(intent) is not Insert:
        return False
    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or descendant_scope.disposition
        not in (
            SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
            SourceDescendantScopeDisposition.MATCHED,
        )
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if type(witness) is not PayloadCompletenessWitness:
        return False
    if type(intent) is Replace:
        if (
            not (
                witness.kind == "complete"
                and witness.tail_policy == "replace_if_target_scope_requires"
            )
            and not (
                witness.kind == "sparse_certified"
                and witness.tail_policy == "preserve_unstated_tail"
                and "mapped_tail_omission" in witness.reasons
            )
            and not (
                witness.kind == "sparse_certified"
                and witness.tail_policy == "preserve_unstated_tail"
                and _fi_target_owned_payload_has_no_omission(resolved_op)
            )
        ):
            return False
        if resolved_op.resolved_action_type != "REPLACE":
            return False
        if legal_operation.action is not StructuralAction.REPLACE:
            return False
    else:
        if (
            witness.kind != "sparse_certified"
            or witness.tail_policy != "preserve_unstated_tail"
        ):
            return False
        if resolved_op.resolved_action_type != "INSERT":
            return False
        if legal_operation.action is not StructuralAction.INSERT:
            return False
    if not resolved_op.targets_whole_unit("subsection"):
        return False
    if type(intent.target) is not NodeTarget:
        return False
    if resolved_target is None or intent.target.address != resolved_target:
        return False
    if intent.target.address != legal_operation.target:
        return False
    if (
        intent.payload != legal_operation.payload
        and legal_operation.payload is not None
    ):
        return False
    if type(intent.contract) is not ExecutionContract:
        return False
    if intent.contract.placeholder is not None:
        return False
    if intent.contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = intent.contract.occupancy
    if type(intent) is Replace:
        if intent.contract.insert_order is not None:
            return False
        if occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE}):
            return False
        if occupancy.allowed_from != frozenset(
            {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
        ):
            return False
        if occupancy.result is not OccupancyClass.SUBSTANTIVE:
            return False
    elif type(intent) is Insert:
        if intent.contract.insert_order is not InsertOrder.SORTED_FAMILY:
            return False
        if intent.anchor is not None:
            return False
        if occupancy.primary_expected_from != frozenset({OccupancyClass.ABSENT}):
            return False
        if occupancy.allowed_from != frozenset(
            {
                OccupancyClass.ABSENT,
                OccupancyClass.SCAFFOLD,
                OccupancyClass.TOMBSTONE,
            }
        ):
            return False
        if occupancy.result is not OccupancyClass.SUBSTANTIVE:
            return False
    else:
        return False
    operation_source = legal_operation.source
    if operation_source is None:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    expected_descendant_target = normalize_section_host_address(resolved_target)
    if descendant_scope.target_address != expected_descendant_target:
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def finland_parent_original_intro_facet_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Sparse-certified whole-intro REPLACE for one subsection host.

    The source payload preserves the unstated tail, so the admitted relation is
    the exact intro facet only. The host subsection and every sibling remain
    conserved by the Core occupancy complement.
    """

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        FacetTarget,
        Replace,
    )
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import FacetKind, StructuralAction
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
        source_descendant_scope_result_is_well_formed,
    )

    if resolved_op is None or type(resolved_op) is not ResolvedOp:
        return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._stamped_recognizers or resolved_op._from_fallback:
        return False
    if resolved_op.provenance is not None:
        return False
    stored_scope = resolved_op.scope_confidence
    if stored_scope is None:
        if resolved_op.scope_provenance_tags:
            return False
    elif (
        type(stored_scope) is not ScopeConfidence
        or stored_scope.tag != "chapter_scope_from_explicit_chunk"
        or stored_scope.source is not ScopeResolutionSource.EXPLICIT_CHUNK
        or stored_scope.confidence is not ScopeResolutionConfidence.EXPLICIT
        or stored_scope.fallback_reason is not None
        or resolved_op.scope_provenance_tags
        not in ((), ("chapter_scope_from_explicit_chunk",))
    ):
        return False

    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if stored_scope is None:
        if original_scope is not None:
            return False
    elif type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    intent = resolved_op.intent
    if type(intent) is not Replace or type(intent.target) is not FacetTarget:
        return False
    if intent.target.facet is not FacetKind.INTRO:
        return False
    host_path = tuple(intent.target.host.path)
    if len(host_path) == 2 and tuple(
        kind for kind, _label in host_path
    ) == ("section", "subsection"):
        scope_host_path = host_path
        chapter_label = ""
    else:
        scope_host_path = _fi_member_target_path_without_part(
            host_path,
            ("chapter", "section", "subsection"),
        )
        if scope_host_path is None:
            return False
        chapter_label = scope_host_path[0][1]
    if host_path[-2][0] != "section" or host_path[-1][0] != "subsection":
        return False
    if stored_scope is not None:
        if (
            stored_scope.resolved_chapter
            != chapter_label
            or tuple(legal_operation.target.path) != host_path
            or legal_operation.target.special is not FacetKind.INTRO
        ):
            return False
    if (
        resolved_target is None
        or tuple(resolved_target.path) != host_path
        or resolved_target.special is not FacetKind.INTRO
    ):
        return False
    if (
        resolved_target is not None
        and any(kind == "chapter" for kind, _label in resolved_target.path)
        and stored_scope is None
    ):
        return False
    parity = resolved_op.scope_authority_parity
    if stored_scope is None:
        if not (
            parity.matches is True
            and parity.runtime is None
            and parity.projection is None
            and parity.mismatch_kind is None
            and resolved_op.resolved_scope_confidence is None
        ):
            return False
    elif (
        resolved_op.resolved_scope_confidence
        != normalize_scope_confidence(
            stored_scope,
            resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
        )
        or parity.matches is not True
        or parity.runtime != resolved_op.resolved_scope_confidence
        or parity.projection != resolved_op.resolved_scope_confidence
        or parity.mismatch_kind is not None
    ):
        return False
    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or not source_descendant_scope_result_is_well_formed(descendant_scope)
        or descendant_scope.disposition
        is not SourceDescendantScopeDisposition.MATCHED
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if (
        type(witness) is not PayloadCompletenessWitness
        or witness.kind != "sparse_certified"
        or witness.tail_policy != "preserve_unstated_tail"
    ):
        return False
    if resolved_op.resolved_action_type != "REPLACE":
        return False
    if legal_operation.action is not StructuralAction.REPLACE:
        return False
    if resolved_target is None or tuple(intent.target.host.path) != host_path:
        return False
    # A facet REPLACE may carry the host section payload on the typed intent and
    # no LO payload; the emitter's exact-intro extraction and the landed facet
    # proof bind the actual payload.
    if type(intent.contract) is not ExecutionContract:
        return False
    if intent.contract.placeholder is not None:
        return False
    if intent.contract.insert_order is not None:
        return False
    if intent.contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = intent.contract.occupancy
    if occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE}):
        return False
    if occupancy.allowed_from != frozenset(
        {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
    ):
        return False
    if occupancy.result is not OccupancyClass.SUBSTANTIVE:
        return False
    operation_source = legal_operation.source
    if operation_source is None:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    if descendant_scope.target_address != normalize_section_host_address(
        resolved_target
    ):
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def finland_parent_original_item_paragraph_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Item-targeted REPLACE/REPEAL landing on the item's paragraph host."""

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        NodeTarget,
        Repeal,
        Replace,
    )
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
    )

    if resolved_op is None or type(resolved_op) is not ResolvedOp:
        return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._stamped_recognizers or resolved_op._from_fallback:
        return False
    if resolved_op.provenance is not None:
        return False
    stored_scope = resolved_op.scope_confidence
    if stored_scope is None:
        if resolved_op.scope_provenance_tags:
            return False
    elif (
        type(stored_scope) is not ScopeConfidence
        or stored_scope.tag != "chapter_scope_from_explicit_chunk"
        or stored_scope.source is not ScopeResolutionSource.EXPLICIT_CHUNK
        or stored_scope.confidence is not ScopeResolutionConfidence.EXPLICIT
        or stored_scope.fallback_reason is not None
        or resolved_op.scope_provenance_tags
        not in ((), ("chapter_scope_from_explicit_chunk",))
    ):
        return False

    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if stored_scope is None:
        if original_scope is not None:
            return False
    elif type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    intent = resolved_op.intent
    if type(intent) is not Replace and type(intent) is not Repeal:
        return False
    if type(intent.target) is not NodeTarget:
        return False
    if (
        resolved_target is None
        or intent.target.address != resolved_target
        or legal_operation.target != resolved_target
        or resolved_target.leaf_kind() != "item"
    ):
        return False
    if (
        resolved_target is not None
        and any(kind == "chapter" for kind, _label in resolved_target.path)
        and stored_scope is None
    ):
        return False
    parity = resolved_op.scope_authority_parity
    if stored_scope is None:
        if not (
            parity.matches is True
            and parity.runtime is None
            and parity.projection is None
            and parity.mismatch_kind is None
            and resolved_op.resolved_scope_confidence is None
        ):
            return False
    elif (
        resolved_op.resolved_scope_confidence
        != normalize_scope_confidence(
            stored_scope,
            resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
        )
        or parity.matches is not True
        or parity.runtime != resolved_op.resolved_scope_confidence
        or parity.projection != resolved_op.resolved_scope_confidence
        or parity.mismatch_kind is not None
    ):
        return False
    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or descendant_scope.disposition
        not in (
            SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
            SourceDescendantScopeDisposition.MATCHED,
        )
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if type(witness) is not PayloadCompletenessWitness:
        return False
    if type(intent) is Replace:
        if (
            witness.kind != "sparse_certified"
            or witness.tail_policy != "preserve_unstated_tail"
            or "mapped_tail_omission" not in witness.reasons
        ):
            return False
        if resolved_op.resolved_action_type != "REPLACE":
            return False
        if legal_operation.action is not StructuralAction.REPLACE:
            return False
    else:
        if not (
            (
                witness.kind == "sparse_certified"
                and witness.tail_policy == "preserve_unstated_tail"
                and "mapped_tail_omission" in witness.reasons
            )
            or (
                witness.kind == "complete"
                and witness.tail_policy == "replace_if_target_scope_requires"
                and "payloadless_repeal_group" in witness.reasons
            )
        ):
            return False
        if resolved_op.resolved_action_type != "REPEAL":
            return False
        if legal_operation.action is not StructuralAction.REPEAL:
            return False
    if type(intent.contract) is not ExecutionContract:
        return False
    if intent.contract.placeholder is not None:
        return False
    if intent.contract.insert_order is not None:
        return False
    if intent.contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = intent.contract.occupancy
    if occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE}):
        return False
    if occupancy.allowed_from != frozenset(
        {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
    ):
        return False
    expected_result = (
        OccupancyClass.SUBSTANTIVE
        if type(intent) is Replace
        else OccupancyClass.TOMBSTONE
    )
    if occupancy.result is not expected_result:
        return False
    operation_source = legal_operation.source
    if operation_source is None:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    if descendant_scope.target_address != normalize_section_host_address(
        resolved_target
    ):
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def finland_parent_original_section_repeal_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    """Whole-section payloadless REPEAL landing one tombstone."""

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        NodeTarget,
        Repeal,
    )
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
    )

    if resolved_op is None or type(resolved_op) is not ResolvedOp:
        return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._stamped_recognizers or resolved_op._from_fallback:
        return False
    if not _fi_member_scope_shape_supported(
        resolved_op,
        allowed_tags=frozenset(
            {
                "chapter_scope_from_explicit_chunk",
                "chapter_scope_from_base_unique_section",
                "chapter_scope_from_base_unique_descendant",
            }
        ),
    ):
        return False
    stored_scope = resolved_op.scope_confidence
    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if stored_scope is None:
        if original_scope is not None:
            return False
    elif type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    intent = resolved_op.intent
    if type(intent) is not Repeal or type(intent.target) is not NodeTarget:
        return False
    if (
        resolved_target is None
        or intent.target.address != resolved_target
        or legal_operation.target != resolved_target
        or resolved_target.leaf_kind() != "section"
    ):
        return False
    if (
        resolved_target is not None
        and any(kind == "chapter" for kind, _label in resolved_target.path)
        and stored_scope is None
    ):
        return False
    parity = resolved_op.scope_authority_parity
    if stored_scope is None:
        if not (
            parity.matches is True
            and parity.runtime is None
            and parity.projection is None
            and parity.mismatch_kind is None
            and resolved_op.resolved_scope_confidence is None
        ):
            return False
    elif (
        resolved_op.resolved_scope_confidence
        != normalize_scope_confidence(
            stored_scope,
            resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
        )
        or parity.matches is not True
        or parity.runtime != resolved_op.resolved_scope_confidence
        or parity.projection != resolved_op.resolved_scope_confidence
        or parity.mismatch_kind is not None
    ):
        return False
    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or descendant_scope.disposition
        not in (
            SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
            SourceDescendantScopeDisposition.MATCHED,
        )
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if (
        type(witness) is not PayloadCompletenessWitness
        or witness.kind != "complete"
        or witness.tail_policy != "replace_if_target_scope_requires"
        or "payloadless_repeal_group" not in witness.reasons
    ):
        return False
    if resolved_op.resolved_action_type != "REPEAL":
        return False
    if legal_operation.action is not StructuralAction.REPEAL:
        return False
    if type(intent.contract) is not ExecutionContract:
        return False
    if intent.contract.placeholder is not None:
        return False
    if intent.contract.insert_order is not None:
        return False
    if intent.contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = intent.contract.occupancy
    if occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE}):
        return False
    if occupancy.allowed_from != frozenset(
        {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
    ):
        return False
    if occupancy.result is not OccupancyClass.TOMBSTONE:
        return False
    operation_source = legal_operation.source
    if operation_source is None:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    if descendant_scope.target_address != normalize_section_host_address(
        resolved_target
    ):
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
    *,
    member: "AppliedGroupMemberEvidence | None" = None,
) -> bool:
    """Exact sparse subsection claim under an authenticated MATCHED host.

    The host scope alone does not select a subsection. Exact assignment and
    member occurrence remain obligations of the sparse projection and ingress.
    Base-derived scope requires the anchored descendant recognizer.
    Complete-profile semantics are deliberately independent of this predicate;
    this check never restamps a fragmentary witness as complete.
    """

    from lawvm.core.canonical_intent import CoverageMode, ExecutionContract, NodeTarget, Replace
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.ops import (
        ResolvedOp,
        ScopeConfidence,
        normalize_scope_confidence,
    )
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
        normalize_section_host_address,
        source_descendant_scope_result_is_well_formed,
    )
    from lawvm.finland.subsection_context_account import domain_candidate_for_resolved_op

    if resolved_op is None:
        return False
    if type(resolved_op) is not ResolvedOp:
        return False
    if not domain_candidate_for_resolved_op(resolved_op):
        return False
    source_lo_transport = resolved_op.source_lo_transport
    if source_lo_transport is not None:
        from lawvm.finland.sparse_source_lo_transport import (
            SparseSourceLOTransportStatus,
            recheck_sparse_source_lo_transport,
        )

        checked_transport = recheck_sparse_source_lo_transport(source_lo_transport)
        if checked_transport.transport_status is not SparseSourceLOTransportStatus.ACCOUNTED:
            return False
        # The retained result must join both sides of lowering: its original
        # operation remains the source occurrence, while its checked successor
        # is exactly the LO carried by this ResolvedOp.  Equality or a copied
        # operation is not sufficient for this occurrence proof.
        if (
            checked_transport.original_source_operation
            is not source_lo_transport.operation.lo
            or checked_transport.transported_operation is not resolved_op.op.lo
        ):
            return False
    if resolved_op.extraction_provenance_tags or resolved_op.target_guessing_provenance_tags:
        return False
    if resolved_op._stamped_recognizers or resolved_op._from_fallback:
        return False
    stored_scope = resolved_op.scope_confidence
    if not _fi_member_scope_shape_supported(
        resolved_op,
        allowed_tags=frozenset(
            {
                "chapter_scope_from_explicit_chunk",
                "chapter_scope_from_base_unique_descendant",
            }
        ),
    ):
        return False
    if stored_scope is not None and (
        (
            stored_scope.tag == "chapter_scope_from_explicit_chunk"
            and resolved_op.provenance is not None
        )
        or (
            stored_scope.tag == "chapter_scope_from_base_unique_descendant"
            and not resolved_op.scope_provenance_tags
        )
    ):
        return False

    legal_operation = resolved_op.op.lo
    if legal_operation is None:
        return False
    resolved_target = resolved_op.resolved_target_address
    original_scope = legal_operation.scope_confidence
    if stored_scope is None:
        if original_scope is not None:
            return False
    elif type(original_scope) is not ScopeConfidence or original_scope != stored_scope:
        return False
    if (
        resolved_target is not None
        and any(kind == "chapter" for kind, _label in resolved_target.path)
        and stored_scope is None
    ):
        from lawvm.finland.subsection_context_account import checked_historical_sparse_target

        if (
            member is None
            or (resolved_op is not member.source_rop and resolved_op is not member.rop)
            or checked_historical_sparse_target(member) is None
        ):
            return False
    if stored_scope is not None:
        intent = resolved_op.intent
        if type(intent) is not Replace or type(intent.target) is not NodeTarget:
            return False
        if resolved_target is None:
            return False
        stored_target_path = tuple(resolved_target.path)
        scope_target_path = _fi_member_target_path_without_part(
            stored_target_path,
            ("chapter", "section", "subsection"),
        )
        if scope_target_path is None:
            return False
        chapter_label = scope_target_path[0][1]
        if (
            stored_scope.resolved_chapter != chapter_label
            or tuple(intent.target.address.path) != stored_target_path
            or tuple(legal_operation.target.path) != stored_target_path
        ):
            return False

    parity = resolved_op.scope_authority_parity
    if stored_scope is None:
        if not (
            parity.matches is True
            and parity.runtime is None
            and parity.projection is None
            and parity.mismatch_kind is None
            and resolved_op.resolved_scope_confidence is None
        ):
            return False
    elif (
        resolved_op.resolved_scope_confidence
        != normalize_scope_confidence(
            stored_scope,
            resolved_chapter=resolved_op.resolved_target_scope_chapter_label,
        )
        or parity.matches is not True
        or parity.runtime != resolved_op.resolved_scope_confidence
        or parity.projection != resolved_op.resolved_scope_confidence
        or parity.mismatch_kind is not None
    ):
        return False
    if type(resolved_op.intent) is not Replace:
        return False
    descendant_scope = resolved_op._source_descendant_scope_result
    if (
        descendant_scope is None
        or not source_descendant_scope_result_is_well_formed(descendant_scope)
        or descendant_scope.disposition
        is not SourceDescendantScopeDisposition.MATCHED
    ):
        return False
    if resolved_op.is_temporary or resolved_op.temporal_activation is not None:
        return False
    witness = resolved_op.payload_completeness
    if (
        type(witness) is not PayloadCompletenessWitness
        or witness.kind != "fragmentary"
        or witness.tail_policy != "preserve_unstated_tail"
    ):
        return False
    if resolved_op.resolved_action_type != "REPLACE":
        return False
    if legal_operation.action is not StructuralAction.REPLACE:
        return False
    if not resolved_op.targets_whole_unit("subsection"):
        return False
    intent = resolved_op.intent
    if type(intent.target) is not NodeTarget:
        return False
    if resolved_target is None or intent.target.address != resolved_target:
        return False
    if intent.target.address != legal_operation.target:
        return False
    if legal_operation.payload is None or intent.payload != legal_operation.payload:
        return False
    if type(intent.contract) is not ExecutionContract:
        return False
    if intent.contract.placeholder is not None:
        return False
    if intent.contract.insert_order is not None:
        return False
    if intent.contract.coverage is not CoverageMode.EXACT:
        return False
    occupancy = intent.contract.occupancy
    if occupancy.primary_expected_from != frozenset({OccupancyClass.SUBSTANTIVE}):
        return False
    if occupancy.allowed_from != frozenset(
        {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
    ):
        return False
    if occupancy.result is not OccupancyClass.SUBSTANTIVE:
        return False
    operation_source = legal_operation.source
    if operation_source is None or resolved_op.resolved_op_source != operation_source:
        return False
    if descendant_scope.source_statute != operation_source.statute_id:
        return False
    if (
        resolved_op.resolved_source_statute
        and resolved_op.resolved_source_statute != operation_source.statute_id
    ):
        return False
    if descendant_scope.target_address != normalize_section_host_address(resolved_target):
        return False
    if descendant_scope.source_text_hash != _source_descendant_scope_text_hash(
        operation_source.raw_text
    ):
        return False
    if (
        resolved_op.move_clause_target_unit_kind is not None
        or resolved_op.move_clause_target_chapter is not None
        or resolved_op.move_clause_target_part is not None
        or resolved_op.body_chapter_move_from is not None
        or resolved_op.post_repeal_item_shift_label is not None
        or resolved_op.post_repeal_item_shift_effect is not None
    ):
        return False
    if (
        legal_operation.text_patch is not None
        or legal_operation.move_destination is not None
        or legal_operation.text_split is not None
        or legal_operation.range_migration is not None
        or legal_operation.parameter_update is not None
    ):
        return False
    return True


def _finland_parent_original_member_emission_profile_supported_either(
    resolved_op: "ResolvedOp | None",  # pep649-forward-ref: runtime-name
) -> bool:
    return (
        finland_parent_original_member_emission_profile_supported(resolved_op)
        or finland_parent_original_subsection_member_emission_profile_supported(
            resolved_op
        )
        or finland_parent_original_intro_facet_member_emission_profile_supported(
            resolved_op
        )
        or finland_parent_original_item_paragraph_member_emission_profile_supported(
            resolved_op
        )
        or finland_parent_original_section_repeal_member_emission_profile_supported(
            resolved_op
        )
        or finland_parent_temporary_section_replace_member_emission_profile_supported(
            resolved_op
        )
        or finland_parent_uncovered_section_replace_member_emission_profile_supported(
            resolved_op
        )
        or finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
            resolved_op
        )
    )


def _finland_parent_removal_capture_projection(capture: object) -> bool:
    """Whether this capture carries an exact true-removal projection.

    A removal projection is its own exact profile: it requires a payloadless
    REPEAL, before-present/after-absent target state, and a full-tree removal
    proof. The later Core correspondence check still owns the final relation.
    """

    from lawvm.finland.replay_history_emission import (
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
    )

    projection = getattr(capture, "projection", None)
    return type(projection) in (
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
    )


def _finland_parent_unassigned_sparse_rows_project_carried_slots(
    capture: "FiAppliedMemberEmissionCapture",
    projection: "FiUnassignedSparsePreserveProjection",
    *,
    storage_root_prefix: tuple[tuple[str, str], ...],
) -> tuple[bool, str]:
    """Check proposed rows against this occurrence's accounted carried_slots."""

    from lawvm.core.ir_helpers import structural_subtree_hash
    from lawvm.finland.replay_history_emission import FiUnassignedSparsePreserveProjection
    from lawvm.finland.subsection_context_account import (
        SubsectionReplaceContextAccount,
        check_subsection_replace_member_occurrence,
    )

    if type(projection) is not FiUnassignedSparsePreserveProjection:
        return False, "projection is not the unassigned sparse preserve witness"
    member = capture.applied_member
    account = member.subsection_replace_context_account
    if type(account) is not SubsectionReplaceContextAccount or not account.accounted:
        return False, "missing accounted subsection replace context for row partition check"
    preparation = account.preparation
    validation = account.validation
    if preparation is None or validation is None:
        return False, "subsection replace context lacks preparation or validation frames"
    occurrence_residuals = check_subsection_replace_member_occurrence(member)
    if occurrence_residuals:
        residual = occurrence_residuals[0]
        return False, f"{residual.code.value}: {residual.message}"
    if projection.process_call_token is not member.subsection_replace_process_call_token:
        return False, "preparation_occurrence_mismatch: projection process seal does not join this member"
    exact_target = member.exact_target_state
    if (
        type(member.full_tree_before) is not IRNode
        or type(member.full_tree_after) is not IRNode
        or exact_target is None
        or exact_target.before_node is not projection.before_target
        or exact_target.after_node is not projection.after_target
    ):
        return False, "row partition check lacks exact endpoint references"
    if projection.target_path != preparation.target_canonical_path:
        return False, "row partition target path does not join this member"
    if capture.normalized_operation.payload != projection.assigned_replacement:
        return False, "assigned portion mismatch on normalized payload"
    if capture.emitted_operation.payload != projection.after_target:
        return False, "assigned portion mismatch on emitted payload"
    if projection.preparation_revision != preparation.preparation_revision:
        return False, "preparation revision seal mismatch"
    if projection.validation_revision != validation.validation_revision:
        return False, "validation revision seal mismatch"
    section_path = projection.target_path[:-1]
    carried_slots = tuple(
        slot
        for slot in preparation.partition.carried_slots
        if slot.role == "carried_live_context"
    )
    if any(slot.live_canonical_path is None for slot in carried_slots):
        return False, "carried partition lacks a canonical path"
    carried_slots = tuple(sorted(
        carried_slots,
        key=lambda slot: (slot.slot_token, slot.live_canonical_path),
    ))
    if tuple(slot.slot_token for slot in carried_slots) != tuple(
        row.slot_token for row in projection.rows
    ):
        return False, "leftover population mismatch against carried slots"
    seen_paths: set[tuple[tuple[str, str], ...]] = set()
    for row in projection.rows:
        if row.carried_canonical_path in seen_paths:
            return False, "repeated carried path in proposed rows"
        seen_paths.add(row.carried_canonical_path)
        matches = tuple(
            slot for slot in carried_slots if slot.slot_token == row.slot_token
        )
        if len(matches) != 1:
            return False, "carried slot unbound for row token"
        origin = matches[0]
        if origin.live_canonical_path != row.carried_canonical_path:
            return False, "row partition mismatch on carried canonical path"
        if origin.preparation_revision != row.preparation_revision:
            return False, "row partition mismatch on preparation revision"
        if structural_subtree_hash(origin.node) != row.before_node_hash:
            return False, "row partition mismatch on before node hash"
        if row.enclosing_section_path != section_path:
            return False, "enclosing section mismatch"
        if row.carried_storage_path != storage_root_prefix + row.carried_canonical_path:
            return False, "row partition mismatch on qualified storage path"
        if row.carried_canonical_path == projection.target_path:
            return False, "carried row must not name the replaced subsection target"
    return True, ""


def _fi_sparse_target_complete_emitted_witness_rule_id(
    capture: "FiAppliedMemberEmissionCapture",
    projection: "FiLandedMemberPayloadProjection",
) -> str | None:
    """Return the emitted witness for one target-complete sparse subsection REPLACE.

    The variant is selected only for a profile-admitted member whose target-owned
    payload has no omission marker. The Core consumer independently re-proves
    that the landed target contains no omission and that the emitted payload
    equals the landed node.
    """

    from lawvm.core.semantic_types import StructuralAction

    witness = projection.payload_completeness
    if (
        witness.kind != "sparse_certified"
        or witness.tail_policy != "preserve_unstated_tail"
        or "mapped_tail_omission" in witness.reasons
    ):
        return None
    if capture.normalized_operation.action is not StructuralAction.REPLACE:
        return None
    emitted_witness_rule_id = capture.emitted_operation.witness_rule_id
    if not emitted_witness_rule_id:
        return None
    rop = capture.applied_member.rop
    if (
        rop is None
        or not _fi_target_owned_payload_has_no_omission(rop)
        or not _finland_parent_original_member_emission_profile_supported_either(rop)
    ):
        return None
    return emitted_witness_rule_id


def _finland_parent_member_emission_correspondence_from_capture(
    capture: "FiAppliedMemberEmissionCapture",
) -> (
    ExactSectionPayloadCorrespondence
    | ExactSubsectionPayloadCorrespondence
    | ExactFacetPayloadCorrespondence
    | ExactItemParagraphCorrespondence
    | ExactItemParagraphRemovalCorrespondence
    | ExactSectionRepealCorrespondence
    | ExactSectionRemovalCorrespondence
    | ExactSparseTargetCompleteSubsectionCorrespondence
    | CarriedSectionHeadingCorrespondence
    | UnassignedSparseSiblingPreserveCorrespondence
    | None
):
    from lawvm.core.semantic_types import FacetKind, StructuralAction
    from lawvm.finland.replay_history_emission import (
        FiAppliedMemberEmissionCapture,
        FiCarriedHeadingProjection,
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
        FiLandedMemberPayloadProjection,
        FiUnassignedSparsePreserveProjection,
    )

    if type(capture) is not FiAppliedMemberEmissionCapture:
        return None
    projection = capture.projection
    if type(projection) is FiUnassignedSparsePreserveProjection:
        storage_root_prefix = _finland_parent_storage_root_prefix_from_original_capture(
            capture
        )
        if storage_root_prefix is None:
            return None
        rows_ok, _detail = _finland_parent_unassigned_sparse_rows_project_carried_slots(
            capture,
            projection,
            storage_root_prefix=storage_root_prefix,
        )
        if not rows_ok:
            return None
        return UnassignedSparseSiblingPreserveCorrespondence(
            payload_completeness=projection.payload_completeness,
            leftover_tokens=tuple(row.slot_token for row in projection.rows),
            rows=projection.rows,
        )
    if type(projection) is FiItemParagraphRemovalProjection:
        from lawvm.finland.replay_history_emission import (
            EXACT_ITEM_NODE_PROJECTION_RULE_ID,
        )

        if (
            capture.emitted_operation.witness_rule_id
            != EXACT_ITEM_NODE_PROJECTION_RULE_ID
        ):
            return None
        return ExactItemParagraphRemovalCorrespondence(
            payload_completeness=projection.payload_completeness,
            emitted_witness_rule_id=EXACT_ITEM_NODE_PROJECTION_RULE_ID,
        )
    if type(projection) is FiSectionRemovalProjection:
        return ExactSectionRemovalCorrespondence(
            payload_completeness=projection.payload_completeness,
        )
    if type(projection) is FiLandedMemberPayloadProjection:
        leaf = projection.target_path[-1][0] if projection.target_path else None
        if leaf == FacetKind.INTRO.value:
            from lawvm.finland.replay_history_emission import (
                EXACT_INTRO_NODE_PROJECTION_RULE_ID,
            )

            if (
                capture.emitted_operation.witness_rule_id
                != EXACT_INTRO_NODE_PROJECTION_RULE_ID
            ):
                return None
            return ExactFacetPayloadCorrespondence(
                payload_completeness=projection.payload_completeness,
                facet=FacetKind.INTRO,
                emitted_witness_rule_id=EXACT_INTRO_NODE_PROJECTION_RULE_ID,
            )
        if (
            leaf == "paragraph"
            and capture.normalized_operation.target.leaf_kind() == "item"
        ):
            from lawvm.finland.replay_history_emission import (
                EXACT_ITEM_NODE_PROJECTION_RULE_ID,
            )

            if (
                capture.emitted_operation.witness_rule_id
                != EXACT_ITEM_NODE_PROJECTION_RULE_ID
            ):
                return None
            return ExactItemParagraphCorrespondence(
                payload_completeness=projection.payload_completeness,
                emitted_witness_rule_id=EXACT_ITEM_NODE_PROJECTION_RULE_ID,
            )
        if leaf == "subsection":
            emitted_witness_rule_id = (
                _fi_sparse_target_complete_emitted_witness_rule_id(
                    capture,
                    projection,
                )
            )
            if emitted_witness_rule_id is not None:
                return ExactSparseTargetCompleteSubsectionCorrespondence(
                    payload_completeness=projection.payload_completeness,
                    emitted_witness_rule_id=emitted_witness_rule_id,
                )
            from lawvm.finland.replay_history_emission import (
                SUPPORTED_SUBSECTION_LANDING_WITNESS_RULE_IDS,
            )

            if (
                capture.emitted_operation.witness_rule_id is not None
                and capture.emitted_operation.witness_rule_id
                != capture.normalized_operation.witness_rule_id
                and capture.emitted_operation.witness_rule_id
                in SUPPORTED_SUBSECTION_LANDING_WITNESS_RULE_IDS
            ):
                return ExactSubsectionPayloadCorrespondence(
                    payload_completeness=projection.payload_completeness,
                    emitted_witness_rule_id=(
                        capture.emitted_operation.witness_rule_id
                    ),
                )
            return ExactSubsectionPayloadCorrespondence(
                payload_completeness=projection.payload_completeness,
            )
        if (
            leaf == "section"
            and capture.normalized_operation.action is StructuralAction.REPEAL
        ):
            return ExactSectionRepealCorrespondence(
                payload_completeness=projection.payload_completeness,
            )
        return ExactSectionPayloadCorrespondence(
            payload_completeness=projection.payload_completeness,
        )
    if type(projection) is FiCarriedHeadingProjection:
        return CarriedSectionHeadingCorrespondence(
            payload_completeness=projection.payload_completeness,
            heading_position=projection.heading_position,
        )
    return None


def _finland_parent_unique_literal_storage_route_node(
    root: IRNode,
    path: tuple[tuple[str, str], ...],
    *,
    storage_root_prefix: tuple[tuple[str, str], ...] = (),
) -> IRNode | None:
    """Join one supplied storage route when every admitted edge is unique and literal.

    Strict unique-literal walk is the default. Duplicate edges are admitted only
    when callers already supplied an exact one-step ``storage_root_prefix`` that
    is the leading step of ``path``. Complete-route uniqueness then selects the
    one literal occurrence; every legal suffix edge stays unique and literal.
    """

    from lawvm.core.tree_ops import find_all, normalized_label_key

    if not path:
        return root

    def strict_unique_literal_walk(
        start: IRNode,
        steps: tuple[tuple[str, str], ...],
    ) -> IRNode | None:
        frontier = (start,)
        for kind, label in steps:
            candidates = tuple(
                child
                for parent in frontier
                for child in parent.children
                if child.kind.value == kind
                and normalized_label_key(child.label)
                == normalized_label_key(label)
            )
            if len(candidates) != 1:
                return None
            candidate = candidates[0]
            if (candidate.kind.value, candidate.label or "") != (kind, label):
                return None
            frontier = (candidate,)
        return frontier[0]

    if storage_root_prefix == ():
        return strict_unique_literal_walk(root, path)

    if len(storage_root_prefix) != 1 or path[:1] != storage_root_prefix:
        return None

    strict = strict_unique_literal_walk(root, path)
    if strict is not None:
        return strict

    # Duplicate admission only at the already-declared one-step prefix.
    frontier = (root,)
    kind, label = storage_root_prefix[0]
    candidates = tuple(
        child
        for parent in frontier
        for child in parent.children
        if child.kind.value == kind
        and normalized_label_key(child.label)
        == normalized_label_key(label)
    )
    prefix_candidates = tuple(
        child
        for child in candidates
        if (child.kind.value, child.label or "") == (kind, label)
    )
    if len(prefix_candidates) < 2:
        return None
    final_kind, final_label = path[-1]
    all_paths = tuple(find_all(root, final_kind, final_label))
    literal_complete = tuple(
        candidate for candidate in all_paths if candidate == path
    )
    normalized_complete = tuple(
        candidate
        for candidate in all_paths
        if len(candidate) == len(path)
        and all(
            step_kind == wanted_kind
            and normalized_label_key(step_label)
            == normalized_label_key(wanted_label)
            for (step_kind, step_label), (wanted_kind, wanted_label) in zip(
                candidate, path, strict=True
            )
        )
    )
    if (
        len(literal_complete) != 1
        or len(normalized_complete) != 1
        or literal_complete[0] != path
        or normalized_complete[0] != path
    ):
        return None
    selected: IRNode | None = None
    for child in prefix_candidates:
        hosted = strict_unique_literal_walk(child, path[1:])
        if hosted is None:
            continue
        if selected is not None:
            return None
        selected = hosted
    return selected


def _finland_parent_storage_prefix_is_supported(
    prefix: tuple[tuple[str, str], ...],
) -> bool:
    """Admit only the existing direct and single body-wrapper FI frames."""

    return prefix in ((), (("hcontainer", ""),))


def _finland_parent_storage_root_prefix_from_original_capture(
    capture: "FiAppliedMemberEmissionCapture",
) -> tuple[tuple[str, str], ...] | None:
    """Propose the unique existing FI storage frame for one original capture."""

    from lawvm.core.mutation_boundary import tree_path_from_legal_address
    from lawvm.core.semantic_types import FacetKind, StructuralAction
    from lawvm.finland._receipt_path_norm import (
        _qualify_canonical_receipt_storage_path,
    )
    from lawvm.finland.promotion_apply_occurrence import FiLandedPathState
    from lawvm.finland.replay_history_emission import (
        FiAppliedMemberEmissionCapture,
        FiCarriedHeadingProjection,
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
        FiLandedMemberPayloadProjection,
        FiUnassignedSparsePreserveProjection,
    )

    if type(capture) is not FiAppliedMemberEmissionCapture:
        return None
    member = capture.applied_member
    operation = capture.normalized_operation
    projection = capture.projection
    projection_after_target = (
        projection.after_target
        if type(projection) is not FiItemParagraphRemovalProjection
        and type(projection) is not FiSectionRemovalProjection
        else None
    )
    if type(projection) not in (
        FiLandedMemberPayloadProjection,
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
        FiCarriedHeadingProjection,
        FiUnassignedSparsePreserveProjection,
    ):
        return None
    removal = type(projection) in (
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
    )
    leaf_kind = operation.target.leaf_kind()
    intro_facet = operation.target.special is FacetKind.INTRO
    item_paragraph = leaf_kind == "item"
    if (
        member.disposition != "APPLIED"
        or member.rop.op.lo is not operation
        or (
            operation.action
            not in (StructuralAction.INSERT, StructuralAction.REPLACE)
            and not (
                operation.action is StructuralAction.REPEAL
                and (item_paragraph or leaf_kind == "section")
            )
        )
        or (
            not intro_facet
            and not item_paragraph
            and leaf_kind not in {"section", "subsection"}
        )
        or (intro_facet and operation.action is not StructuralAction.REPLACE)
        or (
            not intro_facet
            and not item_paragraph
            and operation.target.special is not None
        )
        or operation.target.ordinals
        or operation.target.root is not None
        or type(member.full_tree_before) is not IRNode
        or type(member.full_tree_after) is not IRNode
        or type(member.exact_target_state) is not FiLandedPathState
    ):
        return None
    canonical_path = tree_path_from_legal_address(operation.target)
    if operation.target.special is not None:
        canonical_path = canonical_path + ((str(operation.target.special), ""),)
    if item_paragraph:
        canonical_path = canonical_path[:-1] + (
            ("paragraph", canonical_path[-1][1]),
        )
    exact_target = member.exact_target_state
    if not canonical_path or projection.target_path != canonical_path:
        return None
    if removal:
        if (
            not (item_paragraph or leaf_kind == "section")
            or operation.action is not StructuralAction.REPEAL
            or exact_target.before_node is not projection.before_target
            or exact_target.after_node is not None
        ):
            return None
    elif intro_facet:
        if (
            len(canonical_path) < 2
            or exact_target.path != canonical_path[:-1]
            or projection.before_target is None
            or projection_after_target is None
        ):
            return None
    elif exact_target.path != canonical_path:
        return None
    if removal:
        pass
    elif intro_facet:
        pass
    elif operation.action is StructuralAction.INSERT:
        if (
            projection.before_target is not None
            or projection_after_target is None
            or exact_target.before_node is not None
            or exact_target.after_node is None
        ):
            return None
    elif (
        exact_target.before_node is not projection.before_target
        or exact_target.after_node is not projection_after_target
        or exact_target.before_node is None
        or exact_target.after_node is None
    ):
        return None
    before_storage_path = _qualify_canonical_receipt_storage_path(
        member.full_tree_before,
        canonical_path,
    )
    after_storage_path = _qualify_canonical_receipt_storage_path(
        member.full_tree_after,
        canonical_path,
    )
    if removal:
        if before_storage_path is None or after_storage_path is not None:
            return None
        if (
            len(before_storage_path) < len(canonical_path)
            or before_storage_path[-len(canonical_path) :] != canonical_path
        ):
            return None
        storage_root_prefix = before_storage_path[: -len(canonical_path)]
    elif operation.action is StructuralAction.INSERT:
        if (
            before_storage_path is not None
            or after_storage_path is None
            or len(after_storage_path) < len(canonical_path)
            or after_storage_path[-len(canonical_path) :] != canonical_path
        ):
            return None
        storage_root_prefix = after_storage_path[: -len(canonical_path)]
    else:
        if (
            before_storage_path is None
            or after_storage_path is None
            or before_storage_path != after_storage_path
            or len(before_storage_path) < len(canonical_path)
            or before_storage_path[-len(canonical_path) :] != canonical_path
        ):
            return None
        storage_root_prefix = before_storage_path[: -len(canonical_path)]
    expected_storage_path = (
        before_storage_path if removal else after_storage_path
    )
    if (
        not _finland_parent_storage_prefix_is_supported(storage_root_prefix)
        or storage_root_prefix + canonical_path != expected_storage_path
    ):
        return None
    if removal:
        if before_storage_path is None:
            return None
        before_node = _finland_parent_unique_literal_storage_route_node(
            member.full_tree_before,
            before_storage_path,
            storage_root_prefix=storage_root_prefix,
        )
        if before_node is None or before_node is not projection.before_target:
            return None
        return storage_root_prefix
    if after_storage_path is None:
        return None
    after_node = _finland_parent_unique_literal_storage_route_node(
        member.full_tree_after,
        after_storage_path,
        storage_root_prefix=storage_root_prefix,
    )
    if after_node is None:
        return None
    if intro_facet:
        if before_storage_path is None:
            return None
        before_node = _finland_parent_unique_literal_storage_route_node(
            member.full_tree_before,
            before_storage_path,
            storage_root_prefix=storage_root_prefix,
        )
        if (
            before_node is None
            or after_node != projection_after_target
            or before_node != projection.before_target
        ):
            return None
    else:
        if after_node is not exact_target.after_node:
            return None
        if operation.action is StructuralAction.REPLACE:
            if before_storage_path is None:
                return None
            before_node = _finland_parent_unique_literal_storage_route_node(
                member.full_tree_before,
                before_storage_path,
                storage_root_prefix=storage_root_prefix,
            )
            if before_node is None or before_node is not exact_target.before_node:
                return None
    return storage_root_prefix


def adapt_finland_parent_receiving_to_core_input(
    disagreement: (
        FinlandParentCompositionReceivingAgreement
        | FinlandParentCompositionReceivingDisagreement
        | FinlandParentOutsideOrdinaryCompositionAgreement
    ),
) -> FiParentNeutralProjection:
    """Copy checked-parent originals into Core-neutral custody without admission."""

    if type(disagreement) not in {
        FinlandParentCompositionReceivingDisagreement,
        FinlandParentCompositionReceivingAgreement,
        FinlandParentOutsideOrdinaryCompositionAgreement,
    }:
        raise TypeError("Core parent custody adapter requires an exact checked FI result")
    population = disagreement.expected_population
    candidate = disagreement.candidate
    neutral_population = TimelineParentCompositionSourcePopulation(
        parent_id=population.parent_id,
        replay_mode=population.replay_mode,
        cutoff_date=population.cutoff_date,
        synthesize_repeal_placeholders=population.synthesize_repeal_placeholders,
        replace_same_numbered_section_insert=(
            population.replace_same_numbered_section_insert
        ),
        replace_same_numbered_container_insert=(
            population.replace_same_numbered_container_insert
        ),
        normalize_replay_text=population.normalize_replay_text,
        allows_context_dependent_anchor_resolution=(
            population.allows_context_dependent_anchor_resolution
        ),
        source_slots=tuple(
            TimelineParentCompositionSourceSlot(
                source_work_id=slot.source_work_id,
                order_index=slot.order_index,
                source_parent_id=slot.source_parent_id,
                effective_date=slot.effective_date,
                edge_kind=slot.edge_kind,
                checked_source_formula_requested=(
                    slot.source_formula_request is not None
                ),
            )
            for slot in population.source_slots
        ),
        selection_residuals=tuple(
            TimelineParentSelectionResidual(
                source_work_id=residual.amendment_id,
                rule_id=residual.rule_id,
                blocking=residual.blocking,
            )
            for residual in population.selection_residuals
        ),
        initial_state=population.initial_state,
        initial_revision=population.initial_revision,
    )
    neutral_terminals: list[TimelineParentCompositionProcessTerminal] = []
    emission_bindings_acc: list[FiNeutralMemberEmissionBinding] = []
    source_bindings_acc: list[FiNeutralSourceCompilationBinding] = []
    for terminal in candidate.source_terminals:
        process_evidence = terminal.process_evidence
        checked_evidence = terminal.checked_wave_evidence
        neutral_execution_evidence = None
        if process_evidence is not None:
            from lawvm.finland.promotion_apply_occurrence import FiLandedPathState

            applied_members: list[TimelineParentAppliedMemberEvidence] = []

            fi_member_to_neutral: list[
                tuple[AppliedGroupMemberEvidence, TimelineParentAppliedMemberEvidence]
            ] = []
            for member in process_evidence.applied_members:
                def path_state(
                    row: FiLandedPathState | None,
                ) -> TimelineParentAppliedPathState | None:
                    if row is None:
                        return None
                    if type(row) is not FiLandedPathState:
                        raise TypeError("parent apply path state must be exact")
                    before = row.before_node
                    after = row.after_node
                    if before is not None and type(before) is not IRNode:
                        raise TypeError("parent apply before path node must be exact")
                    if after is not None and type(after) is not IRNode:
                        raise TypeError("parent apply after path node must be exact")
                    return TimelineParentAppliedPathState(
                        path=row.path,
                        before_node=before,
                        after_node=after,
                    )

                neutral_member = TimelineParentAppliedMemberEvidence(
                    source_operation=(
                        member.source_rop.op.lo
                        if member.source_rop is not None
                        else None
                    ),
                    normalized_operation=member.rop.op.lo,
                    disposition=member.disposition,
                    write_receipt=member.write_receipt,
                    write_audit=member.write_audit,
                    boundary_disposition=member.boundary_account.disposition.value,
                    boundary_diagnostic_code=member.boundary_account.diagnostic_code,
                    out_of_scope_paths=tuple(
                        member.boundary_account.out_of_scope_paths
                    ),
                    path_states=tuple(
                        row
                        for row in (
                            path_state(path_row)
                            for path_row in member.path_states
                        )
                        if row is not None
                    ),
                    exact_target_state=path_state(member.exact_target_state),
                    migration_events=tuple(member.migration_events),
                    apply_sequence=member.apply_sequence,
                    process_before_revision=member.process_before_revision,
                    process_after_revision=member.process_after_revision,
                    full_tree_before=(
                        ImmutableIRStateSnapshot(
                            exclusively_owned_root=member.full_tree_before
                        )
                        if type(member.full_tree_before) is IRNode
                        else None
                    ),
                    full_tree_after=(
                        ImmutableIRStateSnapshot(
                            exclusively_owned_root=member.full_tree_after
                        )
                        if type(member.full_tree_after) is IRNode
                        else None
                    ),
                    complete_section_replace_audit_refinement=(
                        member.complete_section_replace_audit_refinement
                    ),
                )
                applied_members.append(neutral_member)
                fi_member_to_neutral.append((member, neutral_member))
            admission = process_evidence.candidate_admission
            from lawvm.finland.replay_history_emission import FiAppliedMemberEmissionCapture

            member_emission_relations: list[TimelineParentMemberEmissionRelationVariant] = []
            projection_account = process_evidence.emission_projection_account
            neutral_pairs = tuple(neutral_projection_pair(pair) for pair in projection_account.pairs) if projection_account is not None else ()
            neutral_account = neutral_projection_account(projection_account, neutral_pairs) if projection_account is not None else None
            terminal_emission_bindings: list[FiNeutralMemberEmissionBinding] = []
            fi_member_by_neutral_id: dict[int, AppliedGroupMemberEvidence] = {}
            for original_capture in process_evidence.member_emission_captures:
                capture = original_member_capture(original_capture)
                if type(capture) is not FiAppliedMemberEmissionCapture:
                    continue
                neutral_matches = tuple(
                    neutral
                    for fi_member, neutral in fi_member_to_neutral
                    if fi_member is capture.applied_member
                )
                if len(neutral_matches) != 1:
                    continue
                neutral_member = neutral_matches[0]
                fi_member_by_neutral_id[id(neutral_member)] = capture.applied_member
                source_rop = capture.applied_member.source_rop
                normalized_rop = capture.applied_member.rop
                if source_rop is None:
                    continue
                removal_capture = _finland_parent_removal_capture_projection(
                    capture
                )
                if not removal_capture:
                    if not _finland_parent_original_member_emission_profile_supported_either(
                        source_rop
                    ):
                        continue
                    if not _finland_parent_original_member_emission_profile_supported_either(
                        normalized_rop
                    ):
                        continue
                # Preserve current capture LO consistency: captured LOs must be
                # the original member references before any relation is proposed.
                if capture.source_operation is not source_rop.op.lo:
                    continue
                if capture.normalized_operation is not normalized_rop.op.lo:
                    continue
                if capture.source_operation is not neutral_member.source_operation:
                    continue
                if capture.normalized_operation is not neutral_member.normalized_operation:
                    continue
                emitted_matches = tuple(
                    operation
                    for operation in admission.input_items
                    if operation is capture.emitted_operation
                )
                if len(emitted_matches) != 1:
                    continue
                correspondence = _finland_parent_member_emission_correspondence_from_capture(
                    capture
                )
                if correspondence is None:
                    continue
                storage_root_prefix = (
                    _finland_parent_storage_root_prefix_from_original_capture(capture)
                )
                if storage_root_prefix is None:
                    continue
                if type(original_capture) is FiProjectedSparseMemberEmissionCapture:
                    pair_matches = tuple(neutral for original, neutral in zip(projection_account.pairs, neutral_pairs, strict=True) if original is original_capture.sanitizer_pair) if projection_account is not None else ()
                    if len(pair_matches) != 1:
                        continue
                    relation = TimelineParentProjectedSparseMemberEmissionRelation(
                        member=neutral_member,
                        original_candidate=capture.emitted_operation,
                        final_operation=original_capture.sanitizer_pair.emitted_operation,
                        payload_correspondence=correspondence,
                        storage_root_prefix=storage_root_prefix,
                        operation_pair=pair_matches[0],
                    )
                else:
                    relation = TimelineParentMemberEmissionRelation(
                        member=neutral_member,
                        emitted_operation=capture.emitted_operation,
                        payload_correspondence=correspondence,
                        storage_root_prefix=storage_root_prefix,
                    )
                member_emission_relations.append(relation)
                terminal_emission_bindings.append(
                    FiNeutralMemberEmissionBinding(
                        original_capture=original_capture,
                        neutral_emission=relation,
                    )
                )
            from lawvm.core.mutation_boundary import tree_path_from_legal_address
            from lawvm.core.semantic_types import StructuralAction

            derivative_groups: dict[
                int, list[TimelineParentDerivativeChildSnapshotEmission]
            ] = {}
            parent_emission_ids = {
                id(
                    row.final_operation
                    if type(row) is TimelineParentProjectedSparseMemberEmissionRelation
                    else row.emitted_operation
                )
                for row in member_emission_relations
            }
            candidate_emission_ids = {
                id(row.original_candidate)
                for row in member_emission_relations
                if type(row) is TimelineParentProjectedSparseMemberEmissionRelation
            }
            for emitted_operation in process_evidence.emitted_operations:
                if id(emitted_operation) in parent_emission_ids:
                    continue
                if id(emitted_operation) in candidate_emission_ids:
                    continue
                matches: list[
                    tuple[
                        int,
                        TimelineParentMemberEmissionRelation,
                        IRNode,
                        AppliedGroupMemberEvidence,
                    ]
                ] = []
                child_kind, child_label = (
                    emitted_operation.target.path[-1]
                    if emitted_operation.target.path
                    else ("", "")
                )
                for relation_index, relation in enumerate(member_emission_relations):
                    if type(relation) is not TimelineParentMemberEmissionRelation:
                        continue
                    if type(
                        relation.payload_correspondence
                    ) is not ExactSectionPayloadCorrespondence:
                        continue
                    member = relation.member
                    fi_member = fi_member_by_neutral_id.get(id(member))
                    if fi_member is None:
                        continue
                    normalized = member.normalized_operation
                    target = member.exact_target_state
                    if normalized is None or target is None or target.after_node is None:
                        continue
                    if normalized.action is not StructuralAction.REPLACE:
                        continue
                    if normalized.target.leaf_kind() != "section":
                        continue
                    if not normalized.witness_rule_id:
                        continue
                    if not (
                        finland_parent_uncovered_section_replace_member_emission_profile_supported(
                            fi_member.rop
                        )
                    ):
                        continue
                    parent_path = tree_path_from_legal_address(normalized.target)
                    if target.path != parent_path:
                        continue
                    if len(emitted_operation.target.path) != len(parent_path) + 1:
                        continue
                    if emitted_operation.target.path[:-1] != parent_path:
                        continue
                    if child_kind not in {"subsection", "item", "paragraph"}:
                        continue
                    after_children = tuple(
                        child
                        for child in target.after_node.children
                        if child.kind.value == child_kind
                        and (child.label or "") == child_label
                    )
                    if len(after_children) != 1:
                        continue
                    after_child = after_children[0]
                    if emitted_operation.payload != after_child:
                        continue
                    if emitted_operation.action not in (
                        StructuralAction.INSERT,
                        StructuralAction.REPLACE,
                    ):
                        continue
                    matches.append((relation_index, relation, after_child, fi_member))
                if len(matches) != 1:
                    continue
                relation_index, relation, _after_child, fi_member = matches[0]
                normalized = relation.member.normalized_operation
                target = relation.member.exact_target_state
                payload_completeness = fi_member.rop.payload_completeness
                if (
                    normalized is None
                    or target is None
                    or not normalized.witness_rule_id
                    or payload_completeness is None
                ):
                    continue
                derivative_groups.setdefault(relation_index, []).append(
                    TimelineParentDerivativeChildSnapshotEmission(
                        emitted_operation=emitted_operation,
                        correspondence=ExactSectionChildSnapshotCorrespondence(
                            parent_path=target.path,
                            child_path=emitted_operation.target.path,
                            payload_completeness=payload_completeness,
                            parent_witness_rule_id=normalized.witness_rule_id,
                        ),
                    )
                )
            for relation_index, derivatives in derivative_groups.items():
                relation = member_emission_relations[relation_index]
                if type(relation) is not TimelineParentMemberEmissionRelation:
                    continue
                replaced_relation = replace(
                    relation,
                    derivative_child_snapshots=tuple(derivatives),
                )
                member_emission_relations[relation_index] = replaced_relation
                terminal_emission_bindings = [
                    (
                        replace(binding, neutral_emission=replaced_relation)
                        if binding.neutral_emission is relation
                        else binding
                    )
                    for binding in terminal_emission_bindings
                ]
            joined_members = tuple(row.member for row in member_emission_relations)
            joined_emissions_list = []
            joined_final_emissions_list = []
            for row in member_emission_relations:
                if type(row) is TimelineParentProjectedSparseMemberEmissionRelation:
                    joined_emissions_list.append(row.original_candidate)
                    joined_final_emissions_list.append(row.final_operation)
                else:
                    joined_emissions_list.append(row.emitted_operation)
                    joined_final_emissions_list.append(row.emitted_operation)
                    joined_emissions_list.extend(
                        derivative.emitted_operation
                        for derivative in row.derivative_child_snapshots
                    )
                    joined_final_emissions_list.extend(
                        derivative.emitted_operation
                        for derivative in row.derivative_child_snapshots
                    )
            joined_emissions = tuple(joined_emissions_list)
            joined_final_emissions = tuple(joined_final_emissions_list)
            unmatched_members = tuple(
                member
                for member in applied_members
                if not any(member is joined for joined in joined_members)
            )
            unmatched_emissions = tuple(
                operation
                for operation in admission.input_items
                if not any(operation is joined for joined in joined_emissions)
            )
            checked_wave = (
                None if checked_evidence is None else checked_evidence.wave_evidence
            )
            checked_empty_ordinary_interval = (
                checked_wave is not None
                and terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
                and process_evidence.rollback is None
                and not process_evidence.resolved_operations
                and not process_evidence.applied_members
                and not process_evidence.member_emission_captures
                and not admission.input_items
                and not admission.accepted_items
                and not admission.rejected_items
                and not process_evidence.emitted_operations
                and not process_evidence.attempted_write_receipts
                and not process_evidence.attempted_write_audits
                and not process_evidence.attempted_mutation_events
                and not process_evidence.attempted_temporal_events
                and not process_evidence.attempted_migration_events
                and not terminal.operations
                and not terminal.write_receipts
                and not terminal.write_audits
                and not terminal.mutation_events
                and not terminal.temporal_events
                and not terminal.migration_events
                and process_evidence.initial_state.same_canonical_tree(
                    terminal.input_state
                )
                and checked_wave.process_pre_state_root
                == terminal.input_state.snapshot_root
                and checked_wave.process_pre_revision == terminal.input_revision
                and checked_wave.process_post_state_root
                == process_evidence.before_apply_state.snapshot_root
                and checked_wave.process_post_revision
                == process_evidence.before_apply_revision
                and process_evidence.attempted_state.same_canonical_tree(
                    process_evidence.before_apply_state
                )
                and process_evidence.returned_state.same_canonical_tree(
                    process_evidence.attempted_state
                )
                and process_evidence.attempted_revision
                == process_evidence.before_apply_revision
                and process_evidence.returned_revision
                == process_evidence.attempted_revision
                and terminal.returned_state is not None
                and terminal.returned_revision is not None
                and terminal.returned_state.same_canonical_tree(
                    process_evidence.returned_state
                )
                and terminal.returned_revision
                == process_evidence.returned_revision
                and checked_wave.process_post_state_root
                == terminal.returned_state.snapshot_root
                and checked_wave.process_post_revision
                == terminal.returned_revision
            )
            unresolved_population: TimelineParentUnresolvedMemberEmissionPopulation | None
            unmatched_final_emissions = tuple(
                operation for operation in process_evidence.emitted_operations
                if not any(operation is joined for joined in joined_final_emissions)
            )
            if unmatched_members or unmatched_emissions or unmatched_final_emissions or check_finland_emission_projection(process_evidence):
                if not applied_members and not admission.input_items:
                    unresolved_reason = (
                        TimelineParentUnresolvedMemberEmissionReason.EMPTY_CAPTURE_NOT_ZERO
                    )
                    unresolved_detail = (
                        "empty ordinary member and emission populations are not a "
                        "successful coverage proof"
                    )
                elif process_evidence.member_emission_captures and (
                    len(member_emission_relations)
                    != len(process_evidence.member_emission_captures)
                ):
                    unresolved_reason = (
                        TimelineParentUnresolvedMemberEmissionReason.UNSUPPORTED_PAYLOAD_PROFILE
                    )
                    unresolved_detail = (
                        "one or more original captures fail the live FI emission profile "
                        "or occurrence join"
                    )
                else:
                    unresolved_reason = (
                        TimelineParentUnresolvedMemberEmissionReason.UNSUPPORTED_POPULATION_TRANSFORMATION
                    )
                    unresolved_detail = (
                        "member and emission populations lack a complete one-to-one "
                        "qualified relation"
                    )
                unresolved_population = TimelineParentUnresolvedMemberEmissionPopulation(
                    applied_members=tuple(applied_members),
                    coalescence_input_operations=tuple(admission.input_items),
                    emitted_operations=tuple(process_evidence.emitted_operations),
                    reason=unresolved_reason,
                    detail=unresolved_detail,
                )
            elif not applied_members and not admission.input_items:
                zero_output_empty_ordinary_interval = (
                    terminal.terminal_kind is FinlandParentSourceTerminalKind.ZERO_OUTPUT
                    and process_evidence.rollback is None
                    and not process_evidence.resolved_operations
                    and not process_evidence.applied_members
                    and not process_evidence.member_emission_captures
                    and not admission.input_items
                    and not admission.accepted_items
                    and not admission.rejected_items
                    and not process_evidence.emitted_operations
                    and not process_evidence.attempted_write_receipts
                    and not process_evidence.attempted_write_audits
                    and not process_evidence.attempted_mutation_events
                    and not process_evidence.attempted_temporal_events
                    and not process_evidence.attempted_migration_events
                    and not terminal.operations
                    and not terminal.write_receipts
                    and not terminal.write_audits
                    and not terminal.mutation_events
                    and not terminal.temporal_events
                    and not terminal.migration_events
                    and process_evidence.initial_state.same_canonical_tree(
                        terminal.input_state
                    )
                    and process_evidence.before_apply_state.same_canonical_tree(
                        terminal.input_state
                    )
                    and process_evidence.before_apply_revision
                    == terminal.input_revision
                    and process_evidence.attempted_state.same_canonical_tree(
                        process_evidence.before_apply_state
                    )
                    and process_evidence.returned_state.same_canonical_tree(
                        process_evidence.attempted_state
                    )
                    and process_evidence.attempted_revision
                    == process_evidence.before_apply_revision
                    and process_evidence.returned_revision
                    == process_evidence.attempted_revision
                    and terminal.returned_state is not None
                    and terminal.returned_revision is not None
                    and terminal.returned_state.same_canonical_tree(
                        process_evidence.returned_state
                    )
                    and terminal.returned_revision
                    == process_evidence.returned_revision
                    and terminal.returned_state.same_canonical_tree(
                        terminal.input_state
                    )
                    and terminal.returned_revision == terminal.input_revision
                )
                if (
                    checked_empty_ordinary_interval
                    or zero_output_empty_ordinary_interval
                ):
                    unresolved_population = None
                else:
                    unresolved_population = TimelineParentUnresolvedMemberEmissionPopulation(
                        applied_members=(),
                        coalescence_input_operations=(),
                        emitted_operations=tuple(process_evidence.emitted_operations),
                        reason=TimelineParentUnresolvedMemberEmissionReason.EMPTY_CAPTURE_NOT_ZERO,
                        detail=(
                            "empty ordinary member and emission populations are not a "
                            "successful coverage proof"
                        ),
                    )
            else:
                unresolved_population = None
            emission_bindings_acc.extend(terminal_emission_bindings)
            neutral_execution_evidence = TimelineParentProcessExecutionEvidence(
                resolved_source_operations=tuple(
                    row.op.lo for row in process_evidence.resolved_operations
                ),
                applied_members=tuple(applied_members),
                # Finland merges no final candidates, so the core carrier's
                # pre-merge and post-merge populations are both the
                # admission input.
                coalescence_input_operations=tuple(admission.input_items),
                coalesced_candidate_operations=tuple(admission.input_items),
                admission_input_operations=tuple(admission.input_items),
                admission_accepted_operations=tuple(admission.accepted_items),
                admission_rejections=tuple(
                    TimelineParentCandidateRejection(
                        candidate_position=row.candidate_position,
                        reason_code=row.reason_code,
                        operation=row.item,
                    )
                    for row in admission.rejected_items
                ),
                emitted_operations=tuple(process_evidence.emitted_operations),
                member_emission_relations=tuple(member_emission_relations),
                unresolved_member_emission_population=unresolved_population,
                projected_sparse_process_account=neutral_account,
            )
        expected_wave = terminal.expected_source_wave
        checked_wave = (
            checked_evidence.wave_evidence
            if checked_evidence is not None
            else None
        )
        if (expected_wave is None) != (checked_wave is None):
            raise ValueError(
                "parent expected and checked source wave evidence must join"
            )
        wave = (
            None
            if expected_wave is None or checked_wave is None
            else TimelineParentCheckedWaveCustody(
                expected_source_wave=expected_wave,
                checked_wave_evidence=checked_wave,
            )
        )
        if process_evidence is None or neutral_execution_evidence is None:
            process_custody = None
        else:
            process_custody = TimelineParentProcessEvidenceCustody(
                initial_state=process_evidence.initial_state,
                before_apply_state=process_evidence.before_apply_state,
                before_apply_revision=process_evidence.before_apply_revision,
                attempted_state=process_evidence.attempted_state,
                attempted_revision=process_evidence.attempted_revision,
                returned_state=process_evidence.returned_state,
                returned_revision=process_evidence.returned_revision,
                execution=neutral_execution_evidence,
            )
        returned = (
            None
            if terminal.returned_state is None or terminal.returned_revision is None
            else TimelineParentProcessReturnCustody(
                state=terminal.returned_state,
                revision=terminal.returned_revision,
            )
        )
        custody = TimelineParentProcessSharedCustody(
            identity=TimelineParentSourceSlotIdentity(
                source_work_id=terminal.source_work_id,
                order_index=terminal.order_index,
                source_formula_request_present=terminal.source_formula_request_present,
            ),
            input_state=terminal.input_state,
            input_revision=terminal.input_revision,
            returned=returned,
            process_evidence=process_custody,
            rails=TimelineParentProcessEffectRails(
                rollback_present=(
                    process_evidence is not None
                    and process_evidence.rollback is not None
                ),
                operations=terminal.operations,
                write_receipts=terminal.write_receipts,
                temporal_events=terminal.temporal_events,
                migration_events=terminal.migration_events,
                unresolved_detail=terminal.unresolved_detail,
                attempted_write_receipts=(
                    process_evidence.attempted_write_receipts
                    if process_evidence is not None
                    else terminal.write_receipts
                ),
                attempted_temporal_events=(
                    process_evidence.attempted_temporal_events
                    if process_evidence is not None
                    else terminal.temporal_events
                ),
                attempted_migration_events=(
                    process_evidence.attempted_migration_events
                    if process_evidence is not None
                    else terminal.migration_events
                ),
                mutation_events=tuple(terminal.mutation_events),
                attempted_mutation_events=(
                    process_evidence.rollback.mutation_events
                    if process_evidence is not None
                    and process_evidence.rollback is not None
                    else process_evidence.attempted_mutation_events
                    if process_evidence is not None
                    else tuple(terminal.mutation_events)
                ),
                write_audits=tuple(terminal.write_audits),
                attempted_write_audits=(
                    process_evidence.attempted_write_audits
                    if process_evidence is not None
                    else tuple(terminal.write_audits)
                ),
            ),
            source_compilation_history_account=(
                terminal.source_compilation_history_account
            ),
        )
        match terminal.terminal_kind:
            case FinlandParentSourceTerminalKind.CHECKED:
                if wave is None:
                    raise ValueError(
                        "checked parent process terminal requires its wave custody"
                    )
                neutral_terminal = TimelineParentCheckedProcessTerminal(
                    custody=custody,
                    wave=wave,
                )
            case FinlandParentSourceTerminalKind.ORDINARY:
                neutral_terminal = TimelineParentOrdinaryProcessTerminal(
                    custody=custody,
                    wave=wave,
                )
            case FinlandParentSourceTerminalKind.ZERO_OUTPUT:
                neutral_terminal = TimelineParentZeroOutputProcessTerminal(
                    custody=custody,
                    wave=wave,
                )
            case FinlandParentSourceTerminalKind.UNAVAILABLE:
                neutral_terminal = TimelineParentUnavailableProcessTerminal(
                    custody=custody,
                    wave=wave,
                )
            case FinlandParentSourceTerminalKind.REJECTED:
                neutral_terminal = TimelineParentRejectedProcessTerminal(
                    custody=custody,
                    wave=wave,
                )
            case FinlandParentSourceTerminalKind.UNRESOLVED:
                neutral_terminal = TimelineParentUnresolvedProcessTerminal(
                    custody=custody,
                    wave=wave,
                )
            case _:
                assert_never(terminal.terminal_kind)
        neutral_terminals.append(neutral_terminal)
        source_bindings_acc.append(FiNeutralSourceCompilationBinding(
            original_terminal=terminal,
            original_parser_operation_partition_results=terminal.parser_operation_partition_results,
            neutral_terminal=neutral_terminal,
            original_source_formula_construction_accounts=terminal.source_formula_construction_accounts,
        ))
    finalization = candidate.finalization
    neutral_finalization = TimelineParentFinalizationCustody(
        before_state=finalization.before_state,
        before_revision=finalization.before_revision,
        returned_state=finalization.returned_state,
        returned_revision=finalization.returned_revision,
        installed_state=finalization.installed_state,
        installed_revision=finalization.installed_revision,
        raw_parent_return=finalization.raw_parent_return,
        raw_parent_return_revision=finalization.raw_parent_return_revision,
        replay_mode=finalization.replay_mode,
        normalize_replay_text=finalization.normalize_replay_text,
        invocation_count=finalization.invocation_count,
        operations_before=finalization.operations_before,
        operations_after=finalization.operations_after,
        temporal_events_before=finalization.temporal_events_before,
        temporal_events_after=finalization.temporal_events_after,
        migration_events_before=finalization.migration_events_before,
        migration_events_after=finalization.migration_events_after,
        write_receipts_before=finalization.write_receipts_before,
        write_receipts_after=finalization.write_receipts_after,
    )
    if candidate.pre_process_state is None or candidate.pre_process_revision is None:
        raise ValueError("parent candidate lost its actual pre-loop body or revision")
    receiving_input = TimelineParentCompositionReceivingInput(
        expected_population=neutral_population,
        base=candidate.base,
        source_terminals=tuple(neutral_terminals),
        pre_process_state=candidate.pre_process_state,
        pre_process_revision=candidate.pre_process_revision,
        finalization=neutral_finalization,
        prepared_input_relation=disagreement.prepared_input_relation,
    )
    return FiParentNeutralProjection(
        receiving_input=receiving_input,
        emission_bindings=tuple(emission_bindings_acc),
        source_bindings=tuple(source_bindings_acc),
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSourceCompilationHistoryBindingAgreement:
    """FI original-binding agreement: proposed matches independent reconstruction."""

    expected_account: TimelineCheckedTransitionHistoryInputAccount | None
    proposed_account: TimelineCheckedTransitionHistoryInputAccount | None


def check_finland_source_compilation_history_binding(
    *,
    proposed: TimelineCheckedTransitionHistoryInputAccount | None,
    expected: TimelineCheckedTransitionHistoryInputAccount | None,
) -> FinlandSourceCompilationHistoryBindingAgreement:
    """Refuse adapter returns that omit or alter independently reconstructed custody.

    ``expected`` must be reconstructed from acquired bytes, denominator, receiving
    relation and eligibility terminals. Parent identity-copy and Core grammar are
    not substitutes for this FI original-binding check.
    """

    if expected is None:
        if proposed is not None:
            raise ValueError(
                "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
                "adapter returned a source-compilation account when independent "
                "reconstruction has an empty negative population"
            )
        return FinlandSourceCompilationHistoryBindingAgreement(
            expected_account=None,
            proposed_account=None,
        )
    if type(expected) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError(
            "source-compilation binding expected account must be the exact history account"
        )
    if proposed is None:
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
            "adapter omitted the source-compilation account despite a nonzero "
            "independent negative population"
        )
    if type(proposed) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError(
            "source-compilation binding proposed account must be the exact history account"
        )
    expected_provenance = expected.source_compilation_provenance
    proposed_provenance = proposed.source_compilation_provenance
    if expected_provenance is None or proposed_provenance is None:
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
            "source-compilation provenance is required on both accounts"
        )
    if (
        proposed_provenance.acquired_revision_root
        != expected_provenance.acquired_revision_root
    ):
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
            "acquired revision root differs from independent reconstruction"
        )
    if (
        proposed_provenance.retained_source_negative_count
        != expected_provenance.retained_source_negative_count
    ):
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
            "source-negative weight differs from independent reconstruction"
        )
    if (
        proposed_provenance.expression_overflow
        != expected_provenance.expression_overflow
        or proposed_provenance.residual_overflow
        != expected_provenance.residual_overflow
        or proposed_provenance.action_overflow
        != expected_provenance.action_overflow
    ):
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
            "overflow commitments differ from independent reconstruction"
        )
    if proposed != expected:
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_BINDING_REFUSED: "
            "adapter account differs from independent reconstruction of "
            "acquired bytes, denominator, receiving relation and eligibility"
        )
    return FinlandSourceCompilationHistoryBindingAgreement(
        expected_account=expected,
        proposed_account=proposed,
    )


def _fi_ir_contains_omission(node: object) -> bool:
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    if type(node) is not IRNode:
        return False
    if node.kind is IRNodeKind.OMISSION:
        return True
    return any(_fi_ir_contains_omission(child) for child in node.children)


def _fi_target_owned_payload_has_no_omission(resolved_op: object) -> bool:
    """Prove the target-owned subsection payload has no omission marker.

    The group-level sparse witness may still carry an omission outside the
    target-owned slot. The target payload must be one exact direct child of the
    group payload and carry no omission of its own.
    """

    from lawvm.finland.ops import ResolvedOp

    if type(resolved_op) is not ResolvedOp:
        return False
    target_payload = resolved_op.amend_sub_ir
    group_payload = resolved_op.muutos_ir
    if target_payload is None or group_payload is None:
        return False
    if _fi_ir_contains_omission(target_payload):
        return False
    return (
        sum(
            1
            for child in group_payload.children
            if child is target_payload or child == target_payload
        )
        == 1
    )


def _finland_parent_original_capture_storage_route(
    *,
    capture: "FiAppliedMemberEmissionCapture",
    captured_member: object,
    exact_target: "FiLandedPathState",
) -> tuple[tuple[tuple[str, str], ...] | None, str | None, str | None]:
    """Qualify one original capture's storage frame and exact endpoints.

    Returns ``(prefix, None, None)`` on success, or ``(None, refusal_path,
    detail)`` when the capture has no unique permitted route. REPLACE captures
    must hold the same route in both trees; INSERT captures are absent before
    the write and routed only after it.
    """

    from lawvm.core.mutation_boundary import tree_path_from_legal_address
    from lawvm.core.semantic_types import FacetKind, StructuralAction
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
    from lawvm.finland._receipt_path_norm import (
        _qualify_canonical_receipt_storage_path,
    )
    from lawvm.finland.replay_history_emission import (
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
    )

    if type(captured_member) is not AppliedGroupMemberEvidence:
        raise TypeError("original capture route requires exact applied-member evidence")
    route_code = (
        "source_terminals.member_emission_captures.storage_root_prefix.original_route"
    )
    endpoint_code = (
        "source_terminals.member_emission_captures.storage_root_prefix.original_endpoint"
    )
    if (
        captured_member.full_tree_before is None
        or captured_member.full_tree_after is None
    ):
        return (
            None,
            route_code,
            "original storage correspondence requires both complete trees",
        )
    canonical_path = tree_path_from_legal_address(capture.normalized_operation.target)
    if capture.normalized_operation.target.special is not None:
        canonical_path = canonical_path + (
            (str(capture.normalized_operation.target.special), ""),
        )
    if capture.normalized_operation.target.leaf_kind() == "item":
        canonical_path = canonical_path[:-1] + (
            ("paragraph", canonical_path[-1][1]),
        )
    is_facet = capture.normalized_operation.target.special is FacetKind.INTRO
    removal = type(capture.projection) in (
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
    )
    if removal:
        expected_before = capture.projection.before_target
        expected_after = None
    elif is_facet:
        from lawvm.finland.replay_history_emission import (
            FiLandedMemberPayloadProjection,
        )

        if type(capture.projection) is not FiLandedMemberPayloadProjection:
            return (
                None,
                route_code,
                "intro facet capture requires the exact landed payload projection",
            )
        expected_before = capture.projection.before_target
        expected_after = capture.projection.after_target
    else:
        expected_before = exact_target.before_node
        expected_after = exact_target.after_node
    before_storage_path = _qualify_canonical_receipt_storage_path(
        captured_member.full_tree_before,
        canonical_path,
    )
    after_storage_path = _qualify_canonical_receipt_storage_path(
        captured_member.full_tree_after,
        canonical_path,
    )
    is_insert = capture.normalized_operation.action is StructuralAction.INSERT
    if removal:
        if (
            capture.normalized_operation.action is not StructuralAction.REPEAL
            or not canonical_path
            or exact_target.path != canonical_path
            or exact_target.before_node is not expected_before
            or exact_target.after_node is not None
            or before_storage_path is None
            or after_storage_path is not None
            or len(before_storage_path) < len(canonical_path)
            or before_storage_path[-len(canonical_path) :] != canonical_path
        ):
            return (
                None,
                route_code,
                "REPEAL removal capture must be uniquely routed only before the write",
            )
        storage_root_prefix = before_storage_path[: -len(canonical_path)]
    elif is_insert:
        if (
            not canonical_path
            or exact_target.path != canonical_path
            or exact_target.before_node is not None
            or exact_target.after_node is None
            or before_storage_path is not None
            or after_storage_path is None
            or len(after_storage_path) < len(canonical_path)
            or after_storage_path[-len(canonical_path) :] != canonical_path
        ):
            return (
                None,
                route_code,
                "INSERT capture must be absent before and uniquely routed after the write",
            )
        storage_root_prefix = after_storage_path[: -len(canonical_path)]
    else:
        if (
            not canonical_path
            or exact_target.path != (canonical_path[:-1] if is_facet else canonical_path)
            or before_storage_path is None
            or after_storage_path is None
            or before_storage_path != after_storage_path
            or len(before_storage_path) < len(canonical_path)
            or before_storage_path[-len(canonical_path) :] != canonical_path
        ):
            return (
                None,
                route_code,
                "original capture has no same unique permitted storage route in both trees",
            )
        storage_root_prefix = before_storage_path[: -len(canonical_path)]
    if not _finland_parent_storage_prefix_is_supported(storage_root_prefix):
        return (
            None,
            route_code,
            "original capture storage frame is not direct or one unlabeled body wrapper",
        )
    if removal:
        if before_storage_path is None:
            return (
                None,
                route_code,
                "REPEAL removal capture has no routed target before the write",
            )
        before_storage_node = _finland_parent_unique_literal_storage_route_node(
            captured_member.full_tree_before,
            before_storage_path,
            storage_root_prefix=storage_root_prefix,
        )
        if before_storage_node is None:
            return (
                None,
                route_code,
                "original storage route has a duplicate normalized edge or nonliteral path step before the write",
            )
        if before_storage_node is not expected_before:
            return (
                None,
                endpoint_code,
                "qualified original route endpoints are not the retained exact target references",
            )
        return storage_root_prefix, None, None
    if after_storage_path is None:
        return (
            None,
            route_code,
            "non-INSERT capture has no routed target after the write",
        )
    after_storage_node = _finland_parent_unique_literal_storage_route_node(
        captured_member.full_tree_after,
        after_storage_path,
        storage_root_prefix=storage_root_prefix,
    )
    if after_storage_node is None:
        return (
            None,
            route_code,
            "original storage route has a duplicate normalized edge or nonliteral path step",
        )
    after_endpoint_mismatch = (
        after_storage_node != expected_after
        if is_facet
        else after_storage_node is not expected_after
    )
    if after_endpoint_mismatch:
        return (
            None,
            endpoint_code,
            "qualified original route endpoints are not the retained exact target references",
        )
    if not is_insert:
        if before_storage_path is None:
            return (None, route_code, "non-INSERT capture has no routed target before the write")
        before_storage_node = _finland_parent_unique_literal_storage_route_node(
            captured_member.full_tree_before,
            before_storage_path,
            storage_root_prefix=storage_root_prefix,
        )
        if before_storage_node is None:
            return (
                None,
                route_code,
                "original storage route has a duplicate normalized edge or nonliteral path step before the write",
            )
        before_endpoint_mismatch = (
            before_storage_node != expected_before
            if is_facet
            else before_storage_node is not expected_before
        )
        if before_endpoint_mismatch:
            return (
                None,
                endpoint_code,
                "qualified original route endpoints are not the retained exact target references",
            )
    return storage_root_prefix, None, None


def _finland_neutral_capture_correspondence_mismatch(
    *,
    capture: "FiAppliedMemberEmissionCapture",
    correspondence: TimelineParentPayloadCorrespondence,
) -> tuple[str, str] | None:
    """Return the proposed-correspondence refusal suffix/detail, or None."""

    from lawvm.core.semantic_types import FacetKind
    from lawvm.finland.replay_history_emission import (
        FiCarriedHeadingProjection,
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
        FiLandedMemberPayloadProjection,
        FiUnassignedSparsePreserveProjection,
    )

    projection = capture.projection
    if type(projection) is FiItemParagraphRemovalProjection:
        if type(correspondence) is not ExactItemParagraphRemovalCorrespondence:
            return (
                "",
                "proposed correspondence variant does not match the original capture projection",
            )
        if correspondence.payload_completeness is not projection.payload_completeness:
            return (
                ".payload_completeness",
                "proposed correspondence did not retain the original completeness witness reference",
            )
        if (
            correspondence.emitted_witness_rule_id
            != capture.emitted_operation.witness_rule_id
        ):
            return (
                ".emitted_witness",
                "proposed item/paragraph removal correspondence does not name the original emitted witness rule",
            )
        return None
    if type(projection) is FiSectionRemovalProjection:
        if type(correspondence) is not ExactSectionRemovalCorrespondence:
            return (
                "",
                "proposed correspondence variant does not match the original capture projection",
            )
        if correspondence.payload_completeness is not projection.payload_completeness:
            return (
                ".payload_completeness",
                "proposed correspondence did not retain the original completeness witness reference",
            )
        return None
    if type(projection) is FiLandedMemberPayloadProjection:
        leaf = projection.target_path[-1][0] if projection.target_path else None
        if leaf == FacetKind.INTRO.value:
            expected_correspondence = ExactFacetPayloadCorrespondence
        elif (
            leaf == "paragraph"
            and capture.normalized_operation.target.leaf_kind() == "item"
        ):
            expected_correspondence = ExactItemParagraphCorrespondence
        elif (
            leaf == "section"
            and capture.normalized_operation.action.value == "repeal"
        ):
            expected_correspondence = ExactSectionRepealCorrespondence
        elif (
            leaf == "subsection"
            and _fi_sparse_target_complete_emitted_witness_rule_id(
                capture,
                projection,
            )
            is not None
        ):
            expected_correspondence = (
                ExactSparseTargetCompleteSubsectionCorrespondence
            )
        elif leaf == "subsection":
            expected_correspondence = ExactSubsectionPayloadCorrespondence
        else:
            expected_correspondence = ExactSectionPayloadCorrespondence
        if type(correspondence) is not expected_correspondence:
            return (
                "",
                "proposed correspondence variant does not match the original capture projection",
            )
        if correspondence.payload_completeness is not projection.payload_completeness:
            return (
                ".payload_completeness",
                "proposed correspondence did not retain the original completeness witness reference",
            )
        if (
            type(correspondence) is ExactFacetPayloadCorrespondence
            and correspondence.facet is not FacetKind.INTRO
        ):
            return (
                ".facet",
                "proposed facet correspondence does not name the original intro facet",
            )
        if (
            type(correspondence) is ExactFacetPayloadCorrespondence
            and correspondence.emitted_witness_rule_id
            != capture.emitted_operation.witness_rule_id
        ):
            return (
                ".emitted_witness",
                "proposed facet correspondence does not name the original emitted witness rule",
            )
        if (
            type(correspondence) is ExactItemParagraphCorrespondence
            and correspondence.emitted_witness_rule_id
            != capture.emitted_operation.witness_rule_id
        ):
            return (
                ".emitted_witness",
                "proposed item/paragraph correspondence does not name the original emitted witness rule",
            )
        if (
            type(correspondence)
            is ExactSparseTargetCompleteSubsectionCorrespondence
            and correspondence.emitted_witness_rule_id
            != capture.emitted_operation.witness_rule_id
        ):
            return (
                ".emitted_witness",
                "proposed sparse target-complete correspondence does not name the original emitted witness rule",
            )
        return None
    if type(projection) is FiCarriedHeadingProjection:
        if type(correspondence) is not CarriedSectionHeadingCorrespondence:
            return (
                "",
                "proposed correspondence variant does not match the original capture projection",
            )
        if correspondence.payload_completeness is not projection.payload_completeness:
            return (
                ".payload_completeness",
                "proposed correspondence did not retain the original completeness witness reference",
            )
        if correspondence.heading_position != projection.heading_position:
            return (
                ".heading_position",
                "proposed heading position does not equal the original capture projection",
            )
        return None
    if type(projection) is FiUnassignedSparsePreserveProjection:
        if type(correspondence) is not UnassignedSparseSiblingPreserveCorrespondence:
            return (
                "",
                "proposed correspondence variant does not match the original capture projection",
            )
        if correspondence.payload_completeness is not projection.payload_completeness:
            return (
                ".payload_completeness",
                "proposed correspondence did not retain the original completeness witness reference",
            )
        if correspondence.rows is not projection.rows:
            return (
                ".rows",
                "proposed correspondence did not retain the original preserve rows",
            )
        if correspondence.leftover_tokens != tuple(
            row.slot_token for row in projection.rows
        ):
            return (
                ".leftover_tokens",
                "proposed leftover token population does not match the capture projection",
            )
        return None
    return (
        "",
        "original capture projection has an unsupported exact type",
    )


def check_finland_parent_neutral_original_copy(
    *,
    expected_population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    receiver_result: FinlandParentCompositionReceivingCheckResult,
    prepared_input_relation: TimelineParentCompilerInputRelation | None,
    proposed_input: TimelineParentCompositionReceivingInput,
    emission_bindings: tuple[FiNeutralMemberEmissionBinding, ...] = (),
    source_bindings: tuple[FiNeutralSourceCompilationBinding, ...] = (),
) -> tuple[FinlandParentReceivingFinding, ...]:
    """Check the adapter proposal against the retained FI originals.

    This is a same-invocation copy check. It does not authorize the proposed
    input, prove normalized-to-emitted legal correspondence, or fill facts that
    the current neutral carrier cannot represent. The caller must retain and
    refuse on every returned finding before composition construction.
    """

    from lawvm.finland.apply_loop_state import (
        AppliedGroupMemberEvidence,
        TimelineCandidateIdentityRejection,
    )
    from lawvm.finland.promotion_apply_occurrence import FiLandedPathState
    from lawvm.finland.subsection_context_account import checked_historical_sparse_target
    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        FinlandSelectedUnitPartitionAgreement,
        check_finland_selected_unit_partition,
    )
    from lawvm.finland.process_result_builder import FinlandCompositionProcessEvidence
    from lawvm.finland.replay_history_emission import (
        FiAppliedMemberEmissionCapture,
        FiCarriedHeadingProjection,
        FiItemParagraphRemovalProjection,
        FiSectionRemovalProjection,
        FiLandedMemberPayloadProjection,
        FiUnassignedSparsePreserveProjection,
    )

    findings: list[FinlandParentReceivingFinding] = []

    def refuse(path: str, detail: str) -> None:
        findings.append(
            FinlandParentReceivingFinding(
                code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
                path=f"neutral_original_copy.{path}",
                detail=detail[:400],
            )
        )

    def same_value(
        path: str,
        proposed: _ParentCopyRow,
        original: _ParentCopyRow,
    ) -> None:
        if proposed != original:
            refuse(path, "proposed neutral field differs from the retained FI original")

    def same_reference(
        path: str,
        proposed: _ParentCopyRow,
        original: _ParentCopyRow,
    ) -> None:
        if proposed is not original:
            refuse(path, "proposed neutral field did not retain the original reference")

    def same_references(
        path: str,
        proposed: tuple[_ParentCopyRow, ...],
        original: tuple[_ParentCopyRow, ...],
    ) -> None:
        _require_reference_population_copy(
            original=original,
            proposed=proposed,
            path=path,
            findings=findings,
        )

    if type(expected_population) is not FinlandParentSourcePopulation:
        refuse("expected_population", "the actual FI selected population is unavailable")
        return tuple(findings)
    if type(candidate) is not FinlandParentCompositionReceivingCandidate:
        refuse("candidate", "the actual FI process candidate is unavailable")
        return tuple(findings)
    if type(receiver_result) not in (
        FinlandParentCompositionReceivingAgreement,
        FinlandParentCompositionReceivingDisagreement,
        FinlandParentOutsideOrdinaryCompositionAgreement,
    ):
        refuse("receiver_result", "the exact FI receiver result is unavailable")
        return tuple(findings)
    if type(proposed_input) is not TimelineParentCompositionReceivingInput:
        refuse("proposed_input", "the adapter did not return the exact neutral carrier")
        return tuple(findings)
    if prepared_input_relation is not None and type(prepared_input_relation) is not TimelineParentCompilerInputRelation:
        refuse("prepared_input_relation", "the actual prepared relation is unavailable")
        return tuple(findings)

    same_reference(
        "receiver_result.expected_population",
        receiver_result.expected_population,
        expected_population,
    )
    same_reference("receiver_result.candidate", receiver_result.candidate, candidate)
    same_reference(
        "receiver_result.prepared_input_relation",
        receiver_result.prepared_input_relation,
        prepared_input_relation,
    )
    same_reference(
        "prepared_input_relation",
        proposed_input.prepared_input_relation,
        prepared_input_relation,
    )

    neutral_population = proposed_input.expected_population
    if type(neutral_population) is not TimelineParentCompositionSourcePopulation:
        refuse("population", "the proposed source population has an unsupported exact type")
        return tuple(findings)
    same_value("population.parent_id", neutral_population.parent_id, expected_population.parent_id)
    same_value("population.replay_mode", neutral_population.replay_mode, expected_population.replay_mode)
    same_value("population.cutoff_date", neutral_population.cutoff_date, expected_population.cutoff_date)
    same_value(
        "population.synthesize_repeal_placeholders",
        neutral_population.synthesize_repeal_placeholders,
        expected_population.synthesize_repeal_placeholders,
    )
    same_value(
        "population.replace_same_numbered_section_insert",
        neutral_population.replace_same_numbered_section_insert,
        expected_population.replace_same_numbered_section_insert,
    )
    same_value(
        "population.replace_same_numbered_container_insert",
        neutral_population.replace_same_numbered_container_insert,
        expected_population.replace_same_numbered_container_insert,
    )
    same_value(
        "population.normalize_replay_text",
        neutral_population.normalize_replay_text,
        expected_population.normalize_replay_text,
    )
    same_value(
        "population.allows_context_dependent_anchor_resolution",
        neutral_population.allows_context_dependent_anchor_resolution,
        expected_population.allows_context_dependent_anchor_resolution,
    )
    same_reference("population.initial_state", neutral_population.initial_state, expected_population.initial_state)
    same_value("population.initial_revision", neutral_population.initial_revision, expected_population.initial_revision)

    if len(neutral_population.source_slots) != len(expected_population.source_slots):
        refuse("population.source_slots", "selected source slot population changed cardinality")
    else:
        original_slot_ids = tuple(slot.source_work_id for slot in expected_population.source_slots)
        neutral_slot_ids = tuple(slot.source_work_id for slot in neutral_population.source_slots)
        if len(set(original_slot_ids)) != len(original_slot_ids) or len(set(neutral_slot_ids)) != len(neutral_slot_ids):
            refuse("population.source_slots", "source slot identity is duplicated or ambiguous")
        else:
            joined_slot_ids: list[str] = []
            for neutral_slot in neutral_population.source_slots:
                if type(neutral_slot) is not TimelineParentCompositionSourceSlot:
                    refuse("population.source_slots", "the proposed source slot has an unsupported exact type")
                    continue
                matches = tuple(
                    slot
                    for slot in expected_population.source_slots
                    if slot.source_work_id == neutral_slot.source_work_id
                )
                if len(matches) != 1:
                    refuse("population.source_slots", "source slot has no unique original source-work join")
                    continue
                original_slot = matches[0]
                joined_slot_ids.append(original_slot.source_work_id)
                same_value(
                    "population.source_slots.source_work_id", neutral_slot.source_work_id, original_slot.source_work_id
                )
                same_value("population.source_slots.order_index", neutral_slot.order_index, original_slot.order_index)
                same_value(
                    "population.source_slots.source_parent_id",
                    neutral_slot.source_parent_id,
                    original_slot.source_parent_id,
                )
                same_value(
                    "population.source_slots.effective_date", neutral_slot.effective_date, original_slot.effective_date
                )
                same_value("population.source_slots.edge_kind", neutral_slot.edge_kind, original_slot.edge_kind)
                same_value(
                    "population.source_slots.checked_source_formula_requested",
                    neutral_slot.checked_source_formula_requested,
                    original_slot.source_formula_request is not None,
                )
            if tuple(joined_slot_ids) != original_slot_ids:
                refuse("population.source_slots", "source slot order changed after source-work joins")

    original_residuals = expected_population.selection_residuals
    neutral_residuals = neutral_population.selection_residuals
    if len(neutral_residuals) != len(original_residuals):
        refuse("population.selection_residuals", "selection residual population changed cardinality")
    else:
        unmatched_residuals = list(range(len(original_residuals)))
        joined_residual_positions: list[int] = []
        for neutral_residual in neutral_residuals:
            if type(neutral_residual) is not TimelineParentSelectionResidual:
                refuse(
                    "population.selection_residuals", "the proposed selection residual has an unsupported exact type"
                )
                continue
            matches = [
                position
                for position in unmatched_residuals
                if (
                    original_residuals[position].amendment_id == neutral_residual.source_work_id
                    and original_residuals[position].rule_id == neutral_residual.rule_id
                    and original_residuals[position].blocking == neutral_residual.blocking
                )
            ]
            if len(matches) != 1:
                refuse(
                    "population.selection_residuals",
                    "selection residual is missing, duplicated, or ambiguous by its retained fields",
                )
                continue
            residual_position = matches[0]
            unmatched_residuals.remove(residual_position)
            joined_residual_positions.append(residual_position)
        if unmatched_residuals:
            refuse("population.selection_residuals", "original selection residuals were omitted")
        elif joined_residual_positions != list(range(len(original_residuals))):
            refuse("population.selection_residuals", "selection residual order changed after field joins")

    same_reference("pre_process_state", proposed_input.pre_process_state, candidate.pre_process_state)
    same_value("pre_process_revision", proposed_input.pre_process_revision, candidate.pre_process_revision)

    original_finalization = candidate.finalization
    proposed_finalization = proposed_input.finalization
    if type(proposed_finalization) is not TimelineParentFinalizationCustody:
        refuse("finalization", "the proposed finalization custody has an unsupported exact type")
        return tuple(findings)
    same_reference("finalization.before_state", proposed_finalization.before_state, original_finalization.before_state)
    same_reference(
        "finalization.returned_state", proposed_finalization.returned_state, original_finalization.returned_state
    )
    same_reference(
        "finalization.installed_state", proposed_finalization.installed_state, original_finalization.installed_state
    )
    same_reference(
        "finalization.raw_parent_return",
        proposed_finalization.raw_parent_return,
        original_finalization.raw_parent_return,
    )
    same_value(
        "finalization.before_revision", proposed_finalization.before_revision, original_finalization.before_revision
    )
    same_value(
        "finalization.returned_revision",
        proposed_finalization.returned_revision,
        original_finalization.returned_revision,
    )
    same_value(
        "finalization.installed_revision",
        proposed_finalization.installed_revision,
        original_finalization.installed_revision,
    )
    same_value(
        "finalization.raw_parent_return_revision",
        proposed_finalization.raw_parent_return_revision,
        original_finalization.raw_parent_return_revision,
    )
    same_value("finalization.replay_mode", proposed_finalization.replay_mode, original_finalization.replay_mode)
    same_value(
        "finalization.normalize_replay_text",
        proposed_finalization.normalize_replay_text,
        original_finalization.normalize_replay_text,
    )
    same_value(
        "finalization.invocation_count", proposed_finalization.invocation_count, original_finalization.invocation_count
    )
    same_references(
        "finalization.operations_before",
        proposed_finalization.operations_before,
        original_finalization.operations_before,
    )
    same_references(
        "finalization.operations_after", proposed_finalization.operations_after, original_finalization.operations_after
    )
    same_references(
        "finalization.temporal_events_before",
        proposed_finalization.temporal_events_before,
        original_finalization.temporal_events_before,
    )
    same_references(
        "finalization.temporal_events_after",
        proposed_finalization.temporal_events_after,
        original_finalization.temporal_events_after,
    )
    same_references(
        "finalization.migration_events_before",
        proposed_finalization.migration_events_before,
        original_finalization.migration_events_before,
    )
    same_references(
        "finalization.migration_events_after",
        proposed_finalization.migration_events_after,
        original_finalization.migration_events_after,
    )
    same_references(
        "finalization.write_receipts_before",
        proposed_finalization.write_receipts_before,
        original_finalization.write_receipts_before,
    )
    same_references(
        "finalization.write_receipts_after",
        proposed_finalization.write_receipts_after,
        original_finalization.write_receipts_after,
    )

    # Validate the FULL supplied binding order against retained capture order
    # across ALL terminals BEFORE per-terminal filtering can erase
    # cross-terminal order. Compare by length + same REFERENCE after unique
    # joins; foreign, duplicate, and reversed bindings each stay named.
    if type(emission_bindings) is not tuple or any(
        type(row) is not FiNeutralMemberEmissionBinding for row in emission_bindings
    ):
        refuse(
            "emission_bindings",
            "emission bindings must be an exact FI projection tuple",
        )
    else:
        all_original_captures = tuple(
            capture
            for original_terminal in candidate.source_terminals
            if original_terminal.process_evidence is not None
            for capture in original_terminal.process_evidence.member_emission_captures
        )
        joined_global_captures: list[FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture] = []
        for binding_index, binding in enumerate(emission_bindings):
            capture_matches = tuple(
                capture
                for capture in all_original_captures
                if capture is binding.original_capture
            )
            if len(capture_matches) != 1:
                refuse(
                    f"emission_bindings[{binding_index}].original_capture",
                    "binding capture is foreign, missing, or ambiguously repeated among original captures",
                )
                continue
            capture = capture_matches[0]
            if any(capture is joined for joined in joined_global_captures):
                refuse(
                    f"emission_bindings[{binding_index}].original_capture",
                    "binding capture is duplicated among the supplied emission bindings",
                )
                continue
            joined_global_captures.append(capture)
        expected_global_captures = tuple(
            capture
            for capture in all_original_captures
            if any(capture is joined for joined in joined_global_captures)
        )
        if len(joined_global_captures) != len(expected_global_captures) or not all(
            left is right
            for left, right in zip(
                joined_global_captures, expected_global_captures, strict=True
            )
        ):
            refuse(
                "emission_bindings.order",
                "emission binding order does not preserve original capture order across terminals",
            )

    if len(proposed_input.source_terminals) != len(candidate.source_terminals):
        refuse("source_terminals", "process terminal population changed cardinality")
        return tuple(findings)
    original_terminal_ids = tuple(terminal.source_work_id for terminal in candidate.source_terminals)
    proposed_terminal_ids = tuple(terminal.source_work_id for terminal in proposed_input.source_terminals)
    if len(set(original_terminal_ids)) != len(original_terminal_ids) or len(set(proposed_terminal_ids)) != len(
        proposed_terminal_ids
    ):
        refuse("source_terminals", "process terminal source-work join is duplicated or ambiguous")
        return tuple(findings)

    if type(source_bindings) is not tuple or any(
        type(row) is not FiNeutralSourceCompilationBinding for row in source_bindings
    ):
        refuse("source_bindings", "source bindings must be an exact FI projection tuple")
    elif len(source_bindings) != len(candidate.source_terminals):
        refuse("source_bindings", "source binding population changed cardinality")
    else:
        for index, (original, neutral, binding) in enumerate(zip(
            candidate.source_terminals, proposed_input.source_terminals, source_bindings, strict=True,
        )):
            path = f"source_bindings[{index}]"
            same_reference(f"{path}.original_terminal", binding.original_terminal, original)
            same_reference(f"{path}.neutral_terminal", binding.neutral_terminal, neutral)
            same_reference(
                f"{path}.original_parser_operation_partition_results",
                binding.original_parser_operation_partition_results,
                original.parser_operation_partition_results,
            )
            same_reference(
                f"{path}.original_source_formula_construction_accounts",
                binding.original_source_formula_construction_accounts,
                original.source_formula_construction_accounts,
            )
            if original.terminal_kind in {
                FinlandParentSourceTerminalKind.CHECKED,
                FinlandParentSourceTerminalKind.ORDINARY,
                FinlandParentSourceTerminalKind.ZERO_OUTPUT,
            }:
                rows = original.parser_operation_partition_results
                if len(rows) == 1 and type(rows[0]) is FinlandSelectedUnitPartitionAgreement:
                    # A caller can construct the receiver result; recompute the
                    # owning checker from the retained operands instead.
                    if type(
                        check_finland_selected_unit_partition(rows[0].inputs)
                    ) is not FinlandSelectedUnitPartitionAgreement:
                        refuse(path, "retained selected unit partition no longer rechecks")
                elif len(rows) != 1 or not isinstance(
                    rows[0],
                    (ParserOperationPartitionAgreement, ParserOperationOutsideFamilyAgreement),
                ):
                    refuse(path, "successful source process lacks one actual partition or outside-family Agreement")
                else:
                    retained = rows[0]
                    inputs = retained.evidence.inputs
                    slot = (
                        expected_population.source_slots[index]
                        if index < len(expected_population.source_slots) else None
                    )
                    if (
                        inputs.affected_work_id != expected_population.parent_id
                        or inputs.affecting_work_id != original.source_work_id
                    ):
                        refuse(path, "retained source partition names a different work pair")
                    fresh = recheck_parser_operation_partition(
                        retained.evidence,
                        base_state=expected_population.initial_state,
                        input_state=original.input_state,
                        input_revision=original.input_revision,
                        source_slot=slot,
                        producer_capture=(
                            expected_population.normalization_capture_for(slot)
                            if slot is not None else None
                        ),
                    )
                    if type(fresh) is ParserOperationOutsideFamilyAgreement and type(retained) is ParserOperationOutsideFamilyAgreement:
                        if original.terminal_kind is FinlandParentSourceTerminalKind.CHECKED:
                            refuse(path, "outside-family source cannot claim checked participation")
                        same_references(f"{path}.original_operations", fresh.original_operations, retained.original_operations)
                        same_references(f"{path}.normalized_operations", fresh.normalized_operations, retained.normalized_operations)
                        same_value(f"{path}.normalized_operation_value_roots", fresh.normalized_operation_value_roots, retained.normalized_operation_value_roots)
                        if original.source_formula_construction_accounts:
                            refuse(path, "outside-family source has an unexpected physical construction result")
                    elif type(fresh) is not ParserOperationPartitionAgreement or type(retained) is not ParserOperationPartitionAgreement:
                        refuse(path, "retained successful source partition no longer reconstructs")
                    else:
                        same_references(f"{path}.selected_operations", fresh.selected_operations, retained.selected_operations)
                        same_references(f"{path}.ordinary_operations", fresh.ordinary_operations, retained.ordinary_operations)
                        if len(original.source_formula_construction_accounts) != (1 if fresh.selected_operations else 0):
                            refuse(
                                f"{path}.original_source_formula_construction_accounts",
                                "source construction population does not match actual selected-family participation",
                            )

    joined_terminal_ids: list[str] = []
    for neutral_terminal in proposed_input.source_terminals:
        if not is_timeline_parent_process_terminal(neutral_terminal):
            refuse("source_terminals", "the proposed process terminal has an unsupported exact type")
            continue
        matches = tuple(
            terminal
            for terminal in candidate.source_terminals
            if terminal.source_work_id == neutral_terminal.source_work_id
        )
        if len(matches) != 1:
            refuse("source_terminals", "process terminal has no unique original source-work join")
            continue
        original_terminal = matches[0]
        joined_terminal_ids.append(original_terminal.source_work_id)
        same_value("source_terminals.source_work_id", neutral_terminal.source_work_id, original_terminal.source_work_id)
        same_value("source_terminals.order_index", neutral_terminal.order_index, original_terminal.order_index)
        same_value(
            "source_terminals.terminal_kind",
            neutral_terminal.disposition_token,
            original_terminal.terminal_kind.value,
        )
        same_value(
            "source_terminals.source_formula_request_present",
            neutral_terminal.source_formula_request_present,
            original_terminal.source_formula_request_present,
        )
        same_reference("source_terminals.input_state", neutral_terminal.input_state, original_terminal.input_state)
        same_value("source_terminals.input_revision", neutral_terminal.input_revision, original_terminal.input_revision)
        same_reference(
            "source_terminals.returned_state", neutral_terminal.returned_state, original_terminal.returned_state
        )
        same_value(
            "source_terminals.returned_revision",
            neutral_terminal.returned_revision,
            original_terminal.returned_revision,
        )
        same_value(
            "source_terminals.process_evidence_present",
            neutral_terminal.process_evidence_present,
            original_terminal.process_evidence is not None,
        )
        same_value(
            "source_terminals.unresolved_detail",
            neutral_terminal.unresolved_detail,
            original_terminal.unresolved_detail,
        )
        same_references("source_terminals.operations", neutral_terminal.operations, original_terminal.operations)
        same_references(
            "source_terminals.write_receipts", neutral_terminal.write_receipts, original_terminal.write_receipts
        )
        same_references(
            "source_terminals.temporal_events", neutral_terminal.temporal_events, original_terminal.temporal_events
        )
        same_references(
            "source_terminals.migration_events", neutral_terminal.migration_events, original_terminal.migration_events
        )
        same_references(
            "source_terminals.mutation_events", neutral_terminal.mutation_events, original_terminal.mutation_events
        )
        same_references("source_terminals.write_audits", neutral_terminal.write_audits, original_terminal.write_audits)
        same_reference(
            "source_terminals.expected_source_wave",
            neutral_terminal.expected_source_wave,
            original_terminal.expected_source_wave,
        )
        same_reference(
            "source_terminals.checked_wave_evidence",
            neutral_terminal.checked_wave_evidence,
            (
                original_terminal.checked_wave_evidence.wave_evidence
                if original_terminal.checked_wave_evidence is not None
                else None
            ),
        )
        same_reference(
            "source_terminals.source_compilation_history_account",
            neutral_terminal.source_compilation_history_account,
            original_terminal.source_compilation_history_account,
        )

        process_evidence = original_terminal.process_evidence
        if process_evidence is None:
            if neutral_terminal.execution_evidence is not None:
                refuse("source_terminals.execution_evidence", "proposal invented process execution evidence")
            if neutral_terminal.process_initial_state is not None:
                refuse(
                    "source_terminals.process_initial_state", "proposal filled an unavailable original process state"
                )
            if neutral_terminal.process_before_apply_state is not None:
                refuse(
                    "source_terminals.process_before_apply_state",
                    "proposal filled an unavailable original process state",
                )
            if neutral_terminal.process_attempted_state is not None:
                refuse(
                    "source_terminals.process_attempted_state", "proposal filled an unavailable original process state"
                )
            if neutral_terminal.process_returned_state is not None:
                refuse(
                    "source_terminals.process_returned_state", "proposal filled an unavailable original process state"
                )
            if neutral_terminal.process_before_apply_revision is not None:
                refuse(
                    "source_terminals.process_before_apply_revision",
                    "proposal filled an unavailable original process revision",
                )
            if neutral_terminal.process_attempted_revision is not None:
                refuse(
                    "source_terminals.process_attempted_revision",
                    "proposal filled an unavailable original process revision",
                )
            if neutral_terminal.process_returned_revision is not None:
                refuse(
                    "source_terminals.process_returned_revision",
                    "proposal filled an unavailable original process revision",
                )
        else:
            if type(process_evidence) is not FinlandCompositionProcessEvidence:
                refuse("source_terminals.process_evidence", "original process evidence has an unsupported exact type")
                continue
            execution_evidence = neutral_terminal.execution_evidence
            if execution_evidence is None:
                refuse("source_terminals.execution_evidence", "proposal omitted original process populations")
                continue
            if type(execution_evidence) is not TimelineParentProcessExecutionEvidence:
                refuse(
                    "source_terminals.execution_evidence",
                    "the proposed process execution evidence has an unsupported exact type",
                )
                continue
            if (
                type(neutral_terminal) is TimelineParentCheckedProcessTerminal
                and execution_evidence.unresolved_member_emission_population is None
                and not execution_evidence.applied_members
                and not execution_evidence.coalescence_input_operations
            ):
                checked_source_evidence = original_terminal.checked_wave_evidence
                checked_wave = (
                    None
                    if checked_source_evidence is None
                    else checked_source_evidence.wave_evidence
                )
                empty_checked_interval_is_proven = (
                    original_terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
                    and original_terminal.expected_source_wave is not None
                    and checked_source_evidence is not None
                    and checked_source_evidence.expected_source_wave
                    is original_terminal.expected_source_wave
                    and checked_wave is not None
                    and process_evidence.rollback is None
                    and not process_evidence.resolved_operations
                    and not process_evidence.applied_members
                    and not process_evidence.member_emission_captures
                    and not process_evidence.candidate_admission.input_items
                    and not process_evidence.candidate_admission.accepted_items
                    and not process_evidence.candidate_admission.rejected_items
                    and not process_evidence.emitted_operations
                    and not process_evidence.unjoined_emission_population.applied_members
                    and not process_evidence.unjoined_emission_population.emitted_operations
                    and not process_evidence.attempted_mutation_events
                    and not process_evidence.attempted_write_audits
                    and not process_evidence.attempted_write_receipts
                    and not process_evidence.attempted_temporal_events
                    and not process_evidence.attempted_migration_events
                    and not original_terminal.operations
                    and not original_terminal.mutation_events
                    and not original_terminal.write_audits
                    and not original_terminal.write_receipts
                    and not original_terminal.temporal_events
                    and not original_terminal.migration_events
                    and not execution_evidence.resolved_source_operations
                    and not execution_evidence.applied_members
                    and not execution_evidence.coalescence_input_operations
                    and not execution_evidence.coalesced_candidate_operations
                    and not execution_evidence.admission_input_operations
                    and not execution_evidence.admission_accepted_operations
                    and not execution_evidence.admission_rejections
                    and not execution_evidence.emitted_operations
                    and not execution_evidence.member_emission_relations
                    and not neutral_terminal.operations
                    and not neutral_terminal.write_receipts
                    and not neutral_terminal.write_audits
                    and not neutral_terminal.mutation_events
                    and not neutral_terminal.temporal_events
                    and not neutral_terminal.migration_events
                    and not neutral_terminal.attempted_write_receipts
                    and not neutral_terminal.attempted_write_audits
                    and not neutral_terminal.attempted_mutation_events
                    and not neutral_terminal.attempted_temporal_events
                    and not neutral_terminal.attempted_migration_events
                    and process_evidence.initial_state.same_canonical_tree(
                        original_terminal.input_state
                    )
                    and checked_wave.process_pre_state_root
                    == original_terminal.input_state.snapshot_root
                    and checked_wave.process_pre_revision
                    == original_terminal.input_revision
                    and checked_wave.process_post_state_root
                    == process_evidence.before_apply_state.snapshot_root
                    and checked_wave.process_post_revision
                    == process_evidence.before_apply_revision
                    and process_evidence.attempted_state.same_canonical_tree(
                        process_evidence.before_apply_state
                    )
                    and process_evidence.returned_state.same_canonical_tree(
                        process_evidence.attempted_state
                    )
                    and process_evidence.attempted_revision
                    == process_evidence.before_apply_revision
                    and process_evidence.returned_revision
                    == process_evidence.attempted_revision
                    and original_terminal.returned_state is not None
                    and original_terminal.returned_revision is not None
                    and original_terminal.returned_state.same_canonical_tree(
                        process_evidence.returned_state
                    )
                    and original_terminal.returned_revision
                    == process_evidence.returned_revision
                    and checked_wave.process_post_state_root
                    == original_terminal.returned_state.snapshot_root
                    and checked_wave.process_post_revision
                    == original_terminal.returned_revision
                )
                if not empty_checked_interval_is_proven:
                    refuse(
                        "source_terminals.execution_evidence.unresolved_member_emission_population",
                        "an empty checked interval lacks complete original process and attempted-event accounting",
                    )
            same_reference(
                "source_terminals.process_initial_state",
                neutral_terminal.process_initial_state,
                process_evidence.initial_state,
            )
            same_reference(
                "source_terminals.process_before_apply_state",
                neutral_terminal.process_before_apply_state,
                process_evidence.before_apply_state,
            )
            same_value(
                "source_terminals.process_before_apply_revision",
                neutral_terminal.process_before_apply_revision,
                process_evidence.before_apply_revision,
            )
            same_reference(
                "source_terminals.process_attempted_state",
                neutral_terminal.process_attempted_state,
                process_evidence.attempted_state,
            )
            same_value(
                "source_terminals.process_attempted_revision",
                neutral_terminal.process_attempted_revision,
                process_evidence.attempted_revision,
            )
            same_reference(
                "source_terminals.process_returned_state",
                neutral_terminal.process_returned_state,
                process_evidence.returned_state,
            )
            same_value(
                "source_terminals.process_returned_revision",
                neutral_terminal.process_returned_revision,
                process_evidence.returned_revision,
            )
            resolved_source_operations = []
            resolved_rows_complete = True
            for row in process_evidence.resolved_operations:
                if row.op.lo is None:
                    resolved_rows_complete = False
                    break
                resolved_source_operations.append(row.op.lo)
            if not resolved_rows_complete:
                refuse(
                    "source_terminals.resolved_source_operations",
                    "an original resolved operation has no exact LegalOperation copy subject",
                )
            else:
                same_references(
                    "source_terminals.resolved_source_operations",
                    execution_evidence.resolved_source_operations,
                    tuple(resolved_source_operations),
                )

            original_members = process_evidence.applied_members
            neutral_members = execution_evidence.applied_members
            if len(neutral_members) != len(original_members):
                refuse("source_terminals.applied_members", "applied member population changed cardinality")
            else:
                unmatched_member_positions = list(range(len(original_members)))
                joined_member_positions: list[int] = []
                for neutral_member in neutral_members:
                    member_matches: list[int] = []
                    for member_position in unmatched_member_positions:
                        original_member = original_members[member_position]
                        if type(original_member) is not AppliedGroupMemberEvidence:
                            continue
                        source_operation = None
                        normalized_operation = None
                        if original_member.source_rop is not None:
                            source_value = original_member.source_rop.op.lo
                            source_operation = source_value
                        normalized_value = original_member.rop.op.lo
                        normalized_operation = normalized_value
                        if (
                            neutral_member.source_operation is source_operation
                            and neutral_member.normalized_operation is normalized_operation
                        ):
                            member_matches.append(member_position)
                    if len(member_matches) != 1:
                        refuse(
                            "source_terminals.applied_members",
                            "member occurrence is missing, duplicated, or ambiguous by original operation references",
                        )
                        continue
                    member_position = member_matches[0]
                    unmatched_member_positions.remove(member_position)
                    joined_member_positions.append(member_position)
                    original_member = original_members[member_position]
                    if type(neutral_member) is not TimelineParentAppliedMemberEvidence:
                        refuse(
                            "source_terminals.applied_members",
                            "the proposed applied member has an unsupported exact type",
                        )
                        continue
                    source_operation = (
                        original_member.source_rop.op.lo if original_member.source_rop is not None else None
                    )
                    normalized_operation = original_member.rop.op.lo
                    same_reference(
                        "source_terminals.applied_members.source_operation",
                        neutral_member.source_operation,
                        source_operation,
                    )
                    same_reference(
                        "source_terminals.applied_members.normalized_operation",
                        neutral_member.normalized_operation,
                        normalized_operation,
                    )
                    same_value(
                        "source_terminals.applied_members.disposition",
                        neutral_member.disposition,
                        original_member.disposition,
                    )
                    same_reference(
                        "source_terminals.applied_members.write_receipt",
                        neutral_member.write_receipt,
                        original_member.write_receipt,
                    )
                    same_reference(
                        "source_terminals.applied_members.write_audit",
                        neutral_member.write_audit,
                        original_member.write_audit,
                    )
                    same_reference(
                        "source_terminals.applied_members.complete_section_replace_audit_refinement",
                        neutral_member.complete_section_replace_audit_refinement,
                        original_member.complete_section_replace_audit_refinement,
                    )
                    same_value(
                        "source_terminals.applied_members.boundary_disposition",
                        neutral_member.boundary_disposition,
                        original_member.boundary_account.disposition.value,
                    )
                    same_value(
                        "source_terminals.applied_members.boundary_diagnostic_code",
                        neutral_member.boundary_diagnostic_code,
                        original_member.boundary_account.diagnostic_code,
                    )
                    same_value(
                        "source_terminals.applied_members.out_of_scope_paths",
                        neutral_member.out_of_scope_paths,
                        original_member.boundary_account.out_of_scope_paths,
                    )
                    same_value(
                        "source_terminals.applied_members.apply_sequence",
                        neutral_member.apply_sequence,
                        original_member.apply_sequence,
                    )
                    same_value(
                        "source_terminals.applied_members.process_before_revision",
                        neutral_member.process_before_revision,
                        original_member.process_before_revision,
                    )
                    same_value(
                        "source_terminals.applied_members.process_after_revision",
                        neutral_member.process_after_revision,
                        original_member.process_after_revision,
                    )
                    if original_member.full_tree_before is None:
                        if neutral_member.full_tree_before is not None:
                            refuse(
                                "source_terminals.applied_members.full_tree_before",
                                "proposal filled an unavailable original tree",
                            )
                    elif (
                        neutral_member.full_tree_before is None
                        or type(neutral_member.full_tree_before)
                        is not ImmutableIRStateSnapshot
                        or neutral_member.full_tree_before.to_ir_node()
                        != original_member.full_tree_before
                    ):
                        refuse(
                            "source_terminals.applied_members.full_tree_before",
                            "proposed snapshot changed the original tree value",
                        )
                    if original_member.full_tree_after is None:
                        if neutral_member.full_tree_after is not None:
                            refuse(
                                "source_terminals.applied_members.full_tree_after",
                                "proposal filled an unavailable original tree",
                            )
                    elif (
                        neutral_member.full_tree_after is None
                        or type(neutral_member.full_tree_after)
                        is not ImmutableIRStateSnapshot
                        or neutral_member.full_tree_after.to_ir_node()
                        != original_member.full_tree_after
                    ):
                        refuse(
                            "source_terminals.applied_members.full_tree_after",
                            "proposed snapshot changed the original tree value",
                        )
                    same_references(
                        "source_terminals.applied_members.migration_events",
                        neutral_member.migration_events,
                        original_member.migration_events,
                    )
                    original_path_states = original_member.path_states
                    neutral_path_states = neutral_member.path_states
                    if len(neutral_path_states) != len(original_path_states):
                        refuse(
                            "source_terminals.applied_members.path_states",
                            "applied path-state population changed cardinality",
                        )
                    else:
                        unmatched_path_positions = list(range(len(original_path_states)))
                        joined_path_positions: list[int] = []
                        for neutral_path_state in neutral_path_states:
                            if type(neutral_path_state) is not TimelineParentAppliedPathState:
                                refuse(
                                    "source_terminals.applied_members.path_states",
                                    "the proposed path state has an unsupported exact type",
                                )
                                continue
                            path_matches = [
                                path_position
                                for path_position in unmatched_path_positions
                                if type(original_path_states[path_position]) is FiLandedPathState
                                and original_path_states[path_position].path == neutral_path_state.path
                            ]
                            if len(path_matches) != 1:
                                refuse(
                                    "source_terminals.applied_members.path_states",
                                    "applied path state has no unique original path join",
                                )
                                continue
                            path_position = path_matches[0]
                            unmatched_path_positions.remove(path_position)
                            joined_path_positions.append(path_position)
                            original_path_state = original_path_states[path_position]
                            same_value(
                                "source_terminals.applied_members.path_states.path",
                                neutral_path_state.path,
                                original_path_state.path,
                            )
                            same_reference(
                                "source_terminals.applied_members.path_states.before_node",
                                neutral_path_state.before_node,
                                original_path_state.before_node,
                            )
                            same_reference(
                                "source_terminals.applied_members.path_states.after_node",
                                neutral_path_state.after_node,
                                original_path_state.after_node,
                            )
                        if unmatched_path_positions:
                            refuse(
                                "source_terminals.applied_members.path_states",
                                "original applied path states were omitted",
                            )
                        elif joined_path_positions != list(range(len(original_path_states))):
                            refuse(
                                "source_terminals.applied_members.path_states",
                                "applied path-state order changed after path joins",
                            )
                    if original_member.exact_target_state is None:
                        if neutral_member.exact_target_state is not None:
                            refuse(
                                "source_terminals.applied_members.exact_target_state",
                                "proposal filled an unavailable target-state row",
                            )
                    elif neutral_member.exact_target_state is None:
                        refuse(
                            "source_terminals.applied_members.exact_target_state",
                            "proposal omitted the original target-state row",
                        )
                    else:
                        if type(neutral_member.exact_target_state) is not TimelineParentAppliedPathState:
                            refuse(
                                "source_terminals.applied_members.exact_target_state",
                                "the proposed target state has an unsupported exact type",
                            )
                            continue
                        same_value(
                            "source_terminals.applied_members.exact_target_state.path",
                            neutral_member.exact_target_state.path,
                            original_member.exact_target_state.path,
                        )
                        same_reference(
                            "source_terminals.applied_members.exact_target_state.before_node",
                            neutral_member.exact_target_state.before_node,
                            original_member.exact_target_state.before_node,
                        )
                        same_reference(
                            "source_terminals.applied_members.exact_target_state.after_node",
                            neutral_member.exact_target_state.after_node,
                            original_member.exact_target_state.after_node,
                        )
                    refinement = original_member.complete_section_replace_audit_refinement
                    if refinement is not None:
                        from lawvm.core.observed_write_audit import (
                            ObservedCompleteSectionReplaceAuditRefinement,
                        )
                        from lawvm.finland.apply_resolved_op import (
                            FI_APPLY_OP_WRITE_HELPER,
                            _normalize_receipt_path_for_comparison,
                            _proves_exact_full_tree_transition,
                            _qualify_exact_complete_section_replace_from_observed_descendants,
                        )
                        from lawvm.finland.statute import ReplayState

                        if type(refinement) is not ObservedCompleteSectionReplaceAuditRefinement:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement",
                                "complete-section audit refinement has an unsupported exact type",
                            )
                            continue
                        source_rop = original_member.source_rop
                        if (
                            source_rop is None
                            or refinement.original_operation is not source_rop.op.lo
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.original_operation",
                                "refinement original operation is not the original source_rop.op.lo reference",
                            )
                            continue
                        if (
                            original_member.full_tree_before is None
                            or original_member.full_tree_after is None
                            or original_member.write_receipt is None
                            or original_member.write_audit is None
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement",
                                "complete-section audit refinement requires original trees and final receipt/audit",
                            )
                            continue
                        recomputed_canonicalized = tuple(
                            _normalize_receipt_path_for_comparison(path)
                            for path in refinement.producer_observed_paths
                        )
                        if recomputed_canonicalized != refinement.canonicalized_observed_paths:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.canonicalized_observed_paths",
                                "canonicalized observed paths do not equal the independently normalized producer paths",
                            )
                            continue
                        resolved_address = source_rop.resolved_target_address
                        if resolved_address is None or not resolved_address.path:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement",
                                "complete-section audit refinement lacks a resolved source target address",
                            )
                            continue
                        bound_path = _normalize_receipt_path_for_comparison(
                            tuple(resolved_address.path)
                        )
                        qualified_target = (
                            _qualify_exact_complete_section_replace_from_observed_descendants(
                                bound_path,
                                refinement.producer_observed_paths,
                                before_state=ReplayState(
                                    original_member.full_tree_before
                                ),
                                after_state=ReplayState(
                                    original_member.full_tree_after
                                ),
                                rop=source_rop,
                            )
                        )
                        selected = refinement.refinement_selected_paths
                        if (
                            len(selected) != 1
                            or qualified_target is None
                            or qualified_target != selected[0]
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.qualifier",
                                "existing complete-section qualifier does not reproduce the retained selected target",
                            )
                            continue
                        exact_target = original_member.exact_target_state
                        if exact_target is None or exact_target.path != selected[0]:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.selected_target",
                                "refinement-selected target is not the enclosing member exact target path",
                            )
                            continue
                        if not _proves_exact_full_tree_transition(
                            original_member.full_tree_before,
                            original_member.full_tree_after,
                            target_path=selected[0],
                            action="REPLACE",
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.transition",
                                "existing full-tree REPLACE transition checker rejects the retained selected target",
                            )
                            continue
                        if refinement.pre_refinement_receipt is original_member.write_receipt:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt",
                                "pre-refinement receipt must remain distinct from the final refined receipt",
                            )
                            continue
                        pre = refinement.pre_refinement_receipt
                        final_receipt = original_member.write_receipt
                        rop_source = source_rop.resolved_op_source
                        expected_anchor = (
                            rop_source.source_anchor if rop_source is not None else None
                        )
                        expected_action = str(source_rop.resolved_action_type or "").lower()
                        if pre.helper != FI_APPLY_OP_WRITE_HELPER:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.helper",
                                "pre-refinement helper is not the FI apply write helper",
                            )
                            continue
                        if pre.action != expected_action or final_receipt.action != expected_action:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.action",
                                "pre/final receipt action does not match the source ResolvedOp action",
                            )
                            continue
                        if pre.source_anchor is not expected_anchor:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.source_anchor",
                                "pre-refinement source_anchor is not the source ResolvedOp anchor",
                            )
                            continue
                        if final_receipt.helper != pre.helper:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.helper",
                                "pre-to-final rewrite changed FI helper provenance",
                            )
                            continue
                        if final_receipt.source_anchor is not pre.source_anchor:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.source_anchor",
                                "pre-to-final rewrite changed FI source_anchor provenance",
                            )
                            continue
                        if pre.bound_target_path != bound_path:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.bound_target_path",
                                "pre-refinement bound path is not the normalized source target",
                            )
                            continue
                        if pre.replaced_paths != recomputed_canonicalized:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.replaced_paths",
                                "pre-refinement replaced paths are not the recomputed canonicalized descendants",
                            )
                            continue
                        if pre.pre_hashes or pre.post_hashes:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.hashes",
                                "pre-refinement receipt hash maps must remain empty",
                            )
                            continue
                        from lawvm.core.write_receipt import DivergenceKind

                        if pre.divergence_kind is not None:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.pre_refinement_receipt.divergence_kind",
                                "pre-refinement divergence_kind must remain absent at retention",
                            )
                            continue
                        if (
                            pre.recovery_rule_ids
                            or pre.migration_rule_ids
                            or pre.fallback_rule_ids
                            or final_receipt.recovery_rule_ids
                            or final_receipt.migration_rule_ids
                            or final_receipt.fallback_rule_ids
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.riders",
                                "source profile refuses unsupported recovery, migration, or fallback riders",
                            )
                            continue
                        if (
                            pre.recovery_rule_ids != final_receipt.recovery_rule_ids
                            or pre.migration_rule_ids != final_receipt.migration_rule_ids
                            or pre.fallback_rule_ids != final_receipt.fallback_rule_ids
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.riders",
                                "pre-to-final rewrite changed FI rider populations or order",
                            )
                            continue
                        if (
                            final_receipt.bound_target_path
                            != final_receipt.landed_primary_path
                        ):
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.final_paths",
                                "final bound/landed paths are not equal in the admitted source profile",
                            )
                            continue
                        if final_receipt.divergence_kind is not DivergenceKind.EXACT_MATCH:
                            refuse(
                                "source_terminals.applied_members.complete_section_replace_audit_refinement.final_divergence_kind",
                                "final divergence_kind does not equal the bound/landed classifier",
                            )
                            continue
                if unmatched_member_positions:
                    refuse("source_terminals.applied_members", "original applied members have no proposed occurrence")
                elif joined_member_positions != list(range(len(original_members))):
                    refuse(
                        "source_terminals.applied_members",
                        "applied member order changed after operation-reference joins",
                    )

            same_references(
                "source_terminals.coalescence_input_operations",
                execution_evidence.coalescence_input_operations,
                process_evidence.candidate_admission.input_items,
            )
            same_references(
                "source_terminals.coalesced_candidate_operations",
                execution_evidence.coalesced_candidate_operations,
                process_evidence.candidate_admission.input_items,
            )
            same_references(
                "source_terminals.admission_input_operations",
                execution_evidence.admission_input_operations,
                process_evidence.candidate_admission.input_items,
            )
            same_references(
                "source_terminals.admission_accepted_operations",
                execution_evidence.admission_accepted_operations,
                process_evidence.candidate_admission.accepted_items,
            )
            original_rejections = process_evidence.candidate_admission.rejected_items
            neutral_rejections = execution_evidence.admission_rejections
            if len(neutral_rejections) != len(original_rejections):
                refuse("source_terminals.admission_rejections", "admission rejection population changed cardinality")
            else:
                unmatched_rejection_positions = list(range(len(original_rejections)))
                joined_rejection_positions: list[int] = []
                for neutral_rejection in neutral_rejections:
                    if type(neutral_rejection) is not TimelineParentCandidateRejection:
                        refuse(
                            "source_terminals.admission_rejections",
                            "the proposed rejection has an unsupported exact type",
                        )
                        continue
                    rejection_matches = [
                        rejection_position
                        for rejection_position in unmatched_rejection_positions
                        if type(original_rejections[rejection_position]) is TimelineCandidateIdentityRejection
                        and original_rejections[rejection_position].item is neutral_rejection.operation
                    ]
                    if len(rejection_matches) != 1:
                        refuse(
                            "source_terminals.admission_rejections",
                            "admission rejection has no unique original operation-reference join",
                        )
                        continue
                    rejection_position = rejection_matches[0]
                    unmatched_rejection_positions.remove(rejection_position)
                    joined_rejection_positions.append(rejection_position)
                    original_rejection = original_rejections[rejection_position]
                    same_reference(
                        "source_terminals.admission_rejections.operation",
                        neutral_rejection.operation,
                        original_rejection.item,
                    )
                    same_value(
                        "source_terminals.admission_rejections.candidate_position",
                        neutral_rejection.candidate_position,
                        original_rejection.candidate_position,
                    )
                    same_value(
                        "source_terminals.admission_rejections.reason_code",
                        neutral_rejection.reason_code,
                        original_rejection.reason_code,
                    )
                if unmatched_rejection_positions:
                    refuse(
                        "source_terminals.admission_rejections", "original admission rejections have no proposed copy"
                    )
                elif joined_rejection_positions != list(range(len(original_rejections))):
                    refuse(
                        "source_terminals.admission_rejections",
                        "admission rejection order changed after operation-reference joins",
                    )
            same_references(
                "source_terminals.emitted_operations",
                execution_evidence.emitted_operations,
                process_evidence.emitted_operations,
            )

            for residual in check_finland_emission_projection(process_evidence):
                refuse(f"source_terminals.{residual.path}", f"{residual.reason.value}: {residual.detail}")
            _check_projection_account_copy(process_evidence, execution_evidence, refuse)
            for original_capture in process_evidence.member_emission_captures:
                capture = original_member_capture(original_capture)
                if type(capture) is not FiAppliedMemberEmissionCapture:
                    refuse(
                        "source_terminals.member_emission_captures", "original capture has an unsupported exact type"
                    )
                    continue
                capture_member_matches = tuple(
                    member for member in process_evidence.applied_members if member is capture.applied_member
                )
                if len(capture_member_matches) != 1:
                    refuse(
                        "source_terminals.member_emission_captures.applied_member",
                        "capture member is missing or ambiguously repeated in the actual process population",
                    )
                    continue
                captured_member = capture_member_matches[0]
                if captured_member.source_rop is None:
                    refuse(
                        "source_terminals.member_emission_captures.source_operation",
                        "capture lacks the original source operation",
                    )
                elif capture.source_operation is not captured_member.source_rop.op.lo:
                    refuse(
                        "source_terminals.member_emission_captures.source_operation",
                        "capture source operation is not the original member reference",
                    )
                if captured_member.source_rop is not None and captured_member.source_rop.source_lo_transport is not None:
                    from lawvm.finland.sparse_source_lo_transport import recheck_sparse_source_lo_transport

                    transport = captured_member.source_rop.source_lo_transport
                    rechecked = recheck_sparse_source_lo_transport(transport, member=captured_member)
                    if not rechecked.accounted or transport.transported_operation is not capture.source_operation or captured_member.rop.source_lo_transport is not transport:
                        refuse(
                            "source_terminals.member_emission_captures.source_lo_transport",
                            "retained source LO transport fails its original preparation/binding recheck",
                        )
                if capture.normalized_operation is not captured_member.rop.op.lo:
                    refuse(
                        "source_terminals.member_emission_captures.normalized_operation",
                        "capture normalized operation is not the original member reference",
                    )
                emitted_capture_matches = tuple(
                    operation
                    for operation in process_evidence.emitted_operations
                    if operation is (original_capture.sanitizer_pair.emitted_operation if type(original_capture) is FiProjectedSparseMemberEmissionCapture else capture.emitted_operation)
                )
                if len(emitted_capture_matches) != 1:
                    refuse(
                        "source_terminals.member_emission_captures.emitted_operation",
                        "captured emission is missing or ambiguous in the actual process output population",
                    )
                coalescence_capture_matches = tuple(
                    operation
                    for operation in process_evidence.candidate_admission.input_items
                    if operation is capture.emitted_operation
                )
                if len(coalescence_capture_matches) != 1:
                    refuse(
                        "source_terminals.member_emission_captures.emitted_operation",
                        "captured emission is missing or ambiguous in the actual admission input population",
                    )
                if type(capture.projection) not in (
                    FiLandedMemberPayloadProjection,
                    FiItemParagraphRemovalProjection,
                    FiSectionRemovalProjection,
                    FiCarriedHeadingProjection,
                    FiUnassignedSparsePreserveProjection,
                ):
                    refuse(
                        "source_terminals.member_emission_captures.projection",
                        "capture projection has an unsupported exact type",
                    )
                    continue
                captured_member = capture.applied_member
                context = captured_member.subsection_replace_context_account
                preparation = context.preparation if context is not None else None
                if preparation is not None and (
                    preparation.physical_target_path != preparation.target_canonical_path
                ):
                    history = preparation.historical_replay_prefix
                    position = original_terminal.order_index
                    if (
                        history is None
                        or not 0 <= position < len(expected_population.source_slots)
                        or history.current_slot is not expected_population.source_slots[position]
                        or history.input_snapshot is not original_terminal.input_state
                        or history.input_revision != original_terminal.input_revision
                        or not _same_typed_occurrence_refs(
                            history.terminals, candidate.source_terminals[:position]
                        )
                        or checked_historical_sparse_target(captured_member)
                        != capture.projection.target_path
                    ):
                        refuse(
                            "source_terminals.member_emission_captures.historical_occurrence",
                            "sparse capture does not bind the cited insertion in this replay prefix",
                        )
                        continue
                if (
                    captured_member.source_rop is None
                    or (
                        not _finland_parent_removal_capture_projection(capture)
                        and (
                            not _finland_parent_original_member_emission_profile_supported_either(
                                captured_member.source_rop
                            )
                            or not _finland_parent_original_member_emission_profile_supported_either(
                                captured_member.rop
                            )
                        )
                    )
                ):
                    continue
                exact_target = captured_member.exact_target_state
                if (
                    type(captured_member.full_tree_before) is not IRNode
                    or type(captured_member.full_tree_after) is not IRNode
                    or exact_target is None
                ):
                    refuse(
                        "source_terminals.member_emission_captures.storage_root_prefix.original_route",
                        "original storage correspondence requires both complete trees and the exact target state",
                    )
                    continue
                (
                    storage_root_prefix,
                    route_refusal_path,
                    route_refusal_detail,
                ) = _finland_parent_original_capture_storage_route(
                    capture=capture,
                    captured_member=captured_member,
                    exact_target=exact_target,
                )
                if storage_root_prefix is None:
                    refuse(
                        route_refusal_path or "source_terminals.member_emission_captures.storage_root_prefix.original_route",
                        route_refusal_detail or "original capture has no unique permitted storage route",
                    )
                    continue
                if type(capture.projection) is FiUnassignedSparsePreserveProjection:
                    rows_ok, rows_detail = _finland_parent_unassigned_sparse_rows_project_carried_slots(
                        capture, capture.projection, storage_root_prefix=storage_root_prefix
                    )
                    if not rows_ok:
                        refuse(
                            "source_terminals.member_emission_captures.unassigned_sparse_partition",
                            rows_detail,
                        )

            # Bind original capture/member/emitted joins BEFORE population order
            # checks on the proposed neutral member-emission relations.
            if type(emission_bindings) is not tuple or any(
                type(row) is not FiNeutralMemberEmissionBinding for row in emission_bindings
            ):
                refuse(
                    "emission_bindings",
                    "emission bindings must be an exact FI projection tuple",
                )
            else:
                terminal_bindings = tuple(
                    binding
                    for binding in emission_bindings
                    if any(
                        capture is binding.original_capture
                        for capture in process_evidence.member_emission_captures
                    )
                )
                proposed_relations = execution_evidence.member_emission_relations
                if len(terminal_bindings) != len(proposed_relations):
                    refuse(
                        "source_terminals.member_emission_relations",
                        "proposed member-emission relations do not join the FI emission bindings",
                    )
                joined_binding_captures: list[FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture] = []
                for binding_index, binding in enumerate(terminal_bindings):
                    binding_path = f"source_terminals.member_emission_bindings[{binding_index}]"
                    capture_matches = tuple(
                        capture
                        for capture in process_evidence.member_emission_captures
                        if capture is binding.original_capture
                    )
                    if len(capture_matches) != 1:
                        refuse(
                            f"{binding_path}.original_capture",
                            "binding capture is missing or ambiguously repeated in the original population",
                        )
                        continue
                    original_capture = capture_matches[0]
                    joined_binding_captures.append(original_capture)
                    capture = original_member_capture(original_capture)
                    relation = binding.neutral_emission
                    if binding_index >= len(proposed_relations) or (
                        proposed_relations[binding_index] is not relation
                    ):
                        refuse(
                            f"{binding_path}.neutral_emission",
                            "binding relation is not the transported proposed relation occurrence",
                        )
                        continue
                    relation_member_matches = tuple(
                        applied_member
                        for applied_member in execution_evidence.applied_members
                        if applied_member is relation.member
                    )
                    if len(relation_member_matches) != 1:
                        refuse(
                            f"{binding_path}.member",
                            "binding member is missing or ambiguous in the proposed applied population",
                        )
                        continue
                    proposed_member = relation_member_matches[0]
                    if proposed_member.source_operation is not capture.source_operation:
                        refuse(
                            f"{binding_path}.source_operation",
                            "proposed relation member source operation is not the original capture reference",
                        )
                    if proposed_member.normalized_operation is not capture.normalized_operation:
                        refuse(
                            f"{binding_path}.normalized_operation",
                            "proposed relation member normalized operation is not the original capture reference",
                        )
                    if type(original_capture) is FiProjectedSparseMemberEmissionCapture:
                        if type(relation) is not TimelineParentProjectedSparseMemberEmissionRelation:
                            refuse(f"{binding_path}.projection.pairs.endpoints", "projected original crossed into a direct neutral relation")
                            continue
                        if relation.final_operation is not original_capture.sanitizer_pair.emitted_operation or relation.operation_pair.candidate_operation is not original_capture.sanitizer_pair.candidate_operation or relation.operation_pair.final_operation is not original_capture.sanitizer_pair.emitted_operation:
                            refuse(f"{binding_path}.projection.pairs.endpoints", "neutral projected endpoints differ from the actual pair")
                        original_account = process_evidence.emission_projection_account
                        copied_account = execution_evidence.projected_sparse_process_account
                        pair_copies = tuple(
                            proposed_pair
                            for actual_pair, proposed_pair in zip(original_account.pairs, copied_account.pairs, strict=False)
                            if actual_pair is original_capture.sanitizer_pair
                        ) if original_account is not None and copied_account is not None else ()
                        if len(pair_copies) != 1 or relation.operation_pair is not pair_copies[0]:
                            refuse(f"{binding_path}.projection.pairs.endpoints", "neutral relation references a foreign or ambiguous process pair")
                        relation_candidate = relation.original_candidate
                    else:
                        if type(relation) is not TimelineParentMemberEmissionRelation:
                            refuse(f"{binding_path}.projection.pairs.endpoints", "direct original crossed into a projected neutral relation")
                            continue
                        relation_candidate = relation.emitted_operation
                    if relation_candidate is not capture.emitted_operation:
                        refuse(
                            f"{binding_path}.emitted_operation",
                            "proposed relation emitted operation is not the original capture reference",
                        )
                    correspondence = relation.payload_correspondence
                    mismatch = _finland_neutral_capture_correspondence_mismatch(
                        capture=capture,
                        correspondence=correspondence,
                    )
                    if mismatch is not None:
                        suffix, detail = mismatch
                        refuse(f"{binding_path}.payload_correspondence{suffix}", detail)
                    original_storage_prefix = (
                        _finland_parent_storage_root_prefix_from_original_capture(
                            capture
                        )
                    )
                    if original_storage_prefix is None:
                        refuse(
                            f"{binding_path}.storage_root_prefix.original",
                            "the original capture has no unique direct or one-wrapper storage path on both full trees",
                        )
                    elif relation.storage_root_prefix is None:
                        refuse(
                            f"{binding_path}.storage_root_prefix",
                            "the proposed relation omitted the independently recomputed storage prefix",
                        )
                    elif relation.storage_root_prefix != original_storage_prefix:
                        refuse(
                            f"{binding_path}.storage_root_prefix",
                            "the proposed storage prefix differs from the retained original capture trees",
                        )
                    source_rop = capture.applied_member.source_rop
                    removal_capture = (
                        _finland_parent_removal_capture_projection(capture)
                    )
                    if source_rop is None:
                        refuse(
                            f"{binding_path}.original_profile.source_rop",
                            "binding lacks the original source ResolvedOp",
                        )
                    elif (
                        not removal_capture
                        and not _finland_parent_original_member_emission_profile_supported_either(
                            source_rop
                        )
                    ):
                        refuse(
                            f"{binding_path}.original_profile",
                            "binding retains a capture outside the live FI original emission profile",
                        )
                    if (
                        not removal_capture
                        and not _finland_parent_original_member_emission_profile_supported_either(
                            capture.applied_member.rop
                        )
                    ):
                        refuse(
                            f"{binding_path}.original_profile",
                            "binding retains a capture outside the live FI original emission profile",
                        )
                expected_terminal_captures = tuple(
                    capture
                    for capture in process_evidence.member_emission_captures
                    if any(capture is joined for joined in joined_binding_captures)
                )
                if len(joined_binding_captures) != len(expected_terminal_captures) or not all(
                    left is right
                    for left, right in zip(
                        joined_binding_captures, expected_terminal_captures, strict=True
                    )
                ):
                    refuse(
                        "source_terminals.member_emission_bindings.order",
                        "emission binding order changed after original-capture joins",
                    )
                unbound_captures = tuple(
                    capture
                    for capture in process_evidence.member_emission_captures
                    if not any(
                        capture is joined for joined in joined_binding_captures
                    )
                )
                if unbound_captures and (
                    execution_evidence.unresolved_member_emission_population is None
                ):
                    refuse(
                        "source_terminals.member_emission_captures",
                        "original capture lacks a binding and has no unresolved population account",
                    )

            same_references(
                "source_terminals.unjoined_emission_population.applied_members",
                process_evidence.unjoined_emission_population.applied_members,
                process_evidence.applied_members,
            )
            same_references(
                "source_terminals.unjoined_emission_population.emitted_operations",
                process_evidence.unjoined_emission_population.emitted_operations,
                process_evidence.emitted_operations,
            )

        same_value(
            "source_terminals.rollback_present",
            neutral_terminal.rollback_present,
            process_evidence is not None and process_evidence.rollback is not None,
        )
        if process_evidence is not None:
            if process_evidence.rollback is not None:
                attempted_mutation_events = process_evidence.rollback.mutation_events
            else:
                attempted_mutation_events = process_evidence.attempted_mutation_events
            attempted_write_receipts = process_evidence.attempted_write_receipts
            attempted_temporal_events = process_evidence.attempted_temporal_events
            attempted_migration_events = process_evidence.attempted_migration_events
        else:
            attempted_mutation_events = original_terminal.mutation_events
            attempted_write_receipts = original_terminal.write_receipts
            attempted_temporal_events = original_terminal.temporal_events
            attempted_migration_events = original_terminal.migration_events
        same_references(
            "source_terminals.attempted_write_receipts",
            neutral_terminal.attempted_write_receipts,
            attempted_write_receipts,
        )
        same_references(
            "source_terminals.attempted_temporal_events",
            neutral_terminal.attempted_temporal_events,
            attempted_temporal_events,
        )
        same_references(
            "source_terminals.attempted_migration_events",
            neutral_terminal.attempted_migration_events,
            attempted_migration_events,
        )
        same_references(
            "source_terminals.attempted_mutation_events",
            neutral_terminal.attempted_mutation_events,
            attempted_mutation_events,
        )
        same_references(
            "source_terminals.attempted_write_audits",
            neutral_terminal.attempted_write_audits,
            (
                process_evidence.attempted_write_audits
                if process_evidence is not None
                else original_terminal.write_audits
            ),
        )
    if tuple(joined_terminal_ids) != original_terminal_ids:
        refuse("source_terminals", "process terminal order changed after source-work joins")

    # Account for every supplied binding against the complete original capture
    # population, including foreign equal-valued copies filtered out per terminal.
    if type(emission_bindings) is tuple and all(
        type(row) is FiNeutralMemberEmissionBinding for row in emission_bindings
    ):
        all_original_captures = tuple(
            capture
            for original_terminal in candidate.source_terminals
            if original_terminal.process_evidence is not None
            for capture in original_terminal.process_evidence.member_emission_captures
        )
        for binding_index, binding in enumerate(emission_bindings):
            capture_matches = tuple(
                capture
                for capture in all_original_captures
                if capture is binding.original_capture
            )
            if len(capture_matches) != 1:
                refuse(
                    f"emission_bindings[{binding_index}].original_capture",
                    "binding capture is foreign, missing, or ambiguously repeated among original captures",
                )

    return tuple(findings)


__all__ = [
    "FinlandCheckedTransitionHistoryIngressAgreement",
    "FinlandCheckedTransitionHistoryIngressCheckResult",
    "FinlandCheckedTransitionHistoryIngressDisagreement",
    "FinlandCheckedTransitionHistoryIngressDisagreementCode",
    "FinlandParentCompositionReceivingAgreement",
    "FinlandParentCompositionReceivingCheckResult",
    "FinlandParentOutsideCompositionCheckResult",
    "FinlandParentOutsideCompositionOutcomeRefusal",
    "FinlandParentOutsideOrdinaryCompositionCheckResult",
    "FinlandParentOutsideOrdinaryCompositionOutcomeRefusal",
    "FiNeutralMemberEmissionBinding",
    "FiParentNeutralProjection",
    "check_finland_checked_transition_history_ingress",
    "check_finland_parent_composition_receiving",
    "check_finland_parent_outside_composition_receiving",
    "check_finland_parent_outside_ordinary_composition_receiving",
    "check_finland_parent_neutral_original_copy",
    "FinlandSourceCompilationHistoryBindingAgreement",
    "check_finland_source_compilation_history_binding",
    "adapt_finland_parent_receiving_to_core_input",
    "finland_parent_original_member_emission_profile_supported",
    "finland_parent_original_subsection_member_emission_profile_supported",
    "finland_parent_uncovered_section_replace_member_emission_profile_supported",
    "finland_parent_unassigned_sparse_subsection_member_emission_profile_supported",
    "parent_candidate_complete_nonempty_all_outside",
    "parent_candidate_outside_ordinary_composition_eligible",
]
