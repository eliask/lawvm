"""Adapt checked W2A/W2B/W2C bodies into the Core-neutral history-input account.

This Finland-local adapter performs no source parse, target resolution,
action execution, temporal planning, or history write.  It consumes only the
accepted checked bodies and their detached immutable snapshots and releases
one ``TimelineCheckedTransitionHistoryInputAccount`` whose every count and
root is derived by Core.  It mints no replay authority; the released account
is non-serving until its own Finland receiving checker
(``checked_transition_history_ingress_check``) and the Core prewrite checker
have both agreed in the same process frame.

Relation table (the receiving owner of each row is named in the identifier)

| Relation | Actual inputs | Obligation and finite cases | Typed outcome |
| --- | --- | --- | --- |
| FI-1 W2A unit to history terminal | checked W2A account/crosswalk, checked W2B closed input/product, explicit W2C account-only residual projection (proved empty by the accepted member-total profile) | exactly one terminal per W2A member crosswalk row and per account-only residual; included members under an outer unavailable/contradicted result stay member-owned; W2B/W2C account residuals stay separate | one Core-neutral terminal per unit |
| FI-2 W2A positive occurrence to W2B terminal | exact occurrence/action pair, W2B occurrence relation, exact outer result reason | exactly one of included-under-produced-plan, included-under-outer-block, history-excluded, applicability-excluded, unavailable fixed date, contradicted fixed date, invalid boundary | continue to one plan member, or one typed zero-output terminal |
| FI-3 produced plan member to W2C disposition | exact produced plan value/member, checked W2C population, consumer result, returned checks | exactly one of ``ReplaceSuccessorInput``, ``ReplaceBenignHeadPreserved``, ``ReplaceRejectedAttempt``, ``ReplaceWithheldAttempt``, ``ReplaceUnavailableAttempt``, ``ReplaceContradictedAttempt``; no W2C row for an outer-blocked member | one terminal |
| FI-4 private sequence and process checkpoints | process-owned ``HistoryIngressProcessCheckpointExpectation`` plus transition context, ordered computations, dispositions, consumer result | the adapter copies each member's checked private pre-attempt revision from its outcome; the two-domain revision relation itself is reconstructed by the receiving checker | committed terminals carry the private pre-attempt revision |
| FI-5 applied disposition to landed content | ``ReplaceSuccessorInput``, complete computation, compiled payload, returned snapshot, exact path, checked postcondition | exact traversal of the supplied immutable returned snapshot at the already checked canonical path; attrs-inclusive equality of the detached landed section to the traversed node and to the compiled payload; whole-afterstate root equality to the checked postcondition; no search, alias, label-only, or fallback branch | ``TimelineCommittedVersionInput`` or fail-loud refusal |
| FI-6 non-applied disposition to receipt/influence | benign proof, checked exclusion, or unresolved domain terminal with exact work/time/scope facts | benign yields a zero-output terminal with its idempotence proof root; exclusions yield nonblocking zero-output terminals; every unresolved terminal yields exactly one influence (derived by Core) | zero-output terminal, plus influence exactly when unresolved |

Known/unknown activation policy (explicit, kind-derived): a known instant is
carried only by members whose produced plan fixed the placement (the W2C
negative dispositions); an exact scope is carried whenever a compiled W2A
occurrence or included plan member fixes the whole-section write region;
every other unresolved unit carries the closed unknown variants and blocks
the whole affected work for every query.

Four-way field freedom of the carriers owned here

| Carrier | Independent semantic values | Jointly constrained | Derived | Independent evidence that may disagree |
| --- | --- | --- | --- | --- |
| ``HistoryIngressProcessCheckpointExpectation`` | the four process-captured pre/post root and revision values | post revision equals pre when the root is unchanged and pre + 1 when it changed by one aggregate installation | ``expectation_root`` | the private transition graph it is later joined to |
| ``FinlandCheckedTransitionOutcomeBodies`` | none; it owns references to the actual checked W2C bodies | consumer result must retain the exact checked population | none | the checker rederives every join |
| ``FinlandCheckedTransitionHistoryIngressInput`` | none; it owns the checked W2A/W2B bodies, the optional W2C bodies, and the checkpoint | W2C bodies present iff a produced plan has members | none | the checker rederives every join |
"""

from dataclasses import dataclass, field
from enum import Enum
import hashlib
from typing import TYPE_CHECKING, ClassVar, final

from lawvm.core.ir import IRNode, IRStatute, LegalOperation
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceFormulaOccurrenceAccount,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.temporal import TemporalEvent
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedTransitionSourceAccountRoots,
    TimelineCommittedVersionInput,
    TimelineEffectiveInstantActivation,
    TimelineHistoryCompositionExpectedWave,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineParentCompilerInputRelation,
    TimelineInfluenceScope,
    TimelineProvedExclusionInput,
    TimelineRequiredEffectUnresolvedInput,
    TimelineSourceCompilationActionOverflowMetadata,
    TimelineSourceCompilationCountedOverflow,
    TimelineSourceCompilationProvenanceRoots,
    TimelineSourceCompilationSourceNegativeArm,
    TimelineSourceCompilationUnitRow,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.amendment_selection import AmendmentSourcePathology
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosureResidual,
    FinlandActualEnactedFixedDateInputCrosswalkRow,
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
    FinlandCheckedActualEnactedFixedDatePlan,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceOccurrence,
)
from lawvm.finland.exact_node_replace_seal_adapter import (
    attrs_inclusive_payload_value_root,
)
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
)
from lawvm.finland.phase_local_admission import FinlandReplaceAttemptPopulation
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionComputation,
    FinlandStructuralReplaceTransitionContext,
)
from lawvm.finland.structural_replace_transition_check import (
    FinlandCheckedStructuralReplaceTransitionPopulation,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
    FinlandStructuralReplaceDisposition,
    ReplaceBenignHeadPreserved,
    ReplaceContradictedAttempt,
    ReplaceRejectedAttempt,
    ReplaceSuccessorInput,
    ReplaceUnavailableAttempt,
    ReplaceWithheldAttempt,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.process_frontend_normalization import FrontendNormalizationCapture
    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        FinlandSourcePartitionResult,
    )
    from lawvm.finland.compiler_source_selection.admit_staged_input import (
        StagedCompilerSourceAdmission,
    )
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionDisagreement,
    )
    from lawvm.core.observed_write_audit import ObservedWriteAudit
    from lawvm.finland.parser_operation_partition import (
        SourceExpressionDenominatorAccount,
        SourceExpressionOverflowCategory,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        FinlandExactWholeSectionReplaceEligibilityAccount,
    )
    from lawvm.finland.parser_denominator_receiving import (
        FinlandParserDenominatorReceivingRelation,
    )
    from lawvm.finland.process_result_builder import (
        FinlandCheckedTransitionHistoryProcessEvidence,
        FinlandCompositionProcessEvidence,
        FinlandProcessPhaseResult,
    )
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
        FinlandSourceFormulaOccurrenceResult,
    )

FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID = (
    "lawvm.fi.checked_transition_history_ingress.whole_section_replace.v1"
)
_CHECKPOINT_DOMAIN = "fi.history_ingress_process_checkpoint_expectation.v1"
_K = TimelineHistoryInputSourceTerminalKind


def expected_history_composition_wave_from_checked_plan(
    *,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> TimelineHistoryCompositionExpectedWave:
    """Capture the exact source/plan denominator before any transition result."""

    if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        raise TypeError("source-wave expectation requires the exact checked handoff")
    if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
        raise TypeError("source-wave expectation requires the exact checked plan")
    crosswalk = checked_plan.closed_input.input_crosswalk
    residual_kinds = {
        FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
        FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
    }
    member_rows = tuple(row for row in crosswalk if row.owner_kind not in residual_kinds)
    positioned_rows = tuple(
        sorted(
            (row for row in member_rows if row.source_member_order is not None),
            key=lambda row: row.source_member_order,
        )
    )
    unpositioned_rows = tuple(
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
                for residual in checked_plan.closed_input.residuals
            ]
        )
    )
    product = checked_plan.product
    plan_members = product.plan.members if type(product) is Produced else ()
    plan_value_root = product.plan.plan_value_root if type(product) is Produced else None
    effective_date = (
        product.plan.waves[0].effective_dates[0]
        if type(product) is Produced and product.plan.waves
        else None
    )
    request = checked_handoff.account.source_population.request
    return TimelineHistoryCompositionExpectedWave(
        affecting_work_id=request.affecting_work_id,
        affected_work_id=request.affected_work_id,
        checked_input_account_root=checked_handoff.account.account_root,
        checked_closure_root=checked_plan.closed_input.closed_input_root,
        checked_plan_account_root=product.account.account_root,
        plan_value_root=plan_value_root,
        effective_date=effective_date,
        source_member_refs=tuple(row.input_ref for row in positioned_rows),
        unpositioned_source_member_refs=tuple(
            row.input_ref for row in unpositioned_rows
        ),
        account_residual_refs=residual_refs,
        plan_member_refs=tuple(member.member_ref for member in plan_members),
        plan_member_source_refs=tuple(
            member.occurrence_id for member in plan_members
        ),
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


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class HistoryIngressProcessCheckpointExpectation:
    """Process-owned pre/post state root and revision pairs (FI-4 anchors).

    The pre pair is captured before the transition call; the post pair is
    captured after the checked positive fold is installed, or is the unchanged
    pair when no process installation occurs.  These are expected inputs, not
    fields copied from the graph under test.  The process revision changes by
    exactly one aggregate installation; it is never the private per-applied
    member revision.
    """

    pre_w2c_state_root: str
    pre_w2c_revision: int
    post_w2c_state_root: str
    post_w2c_revision: int
    expectation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.pre_w2c_state_root, "pre_w2c_state_root")
        _require_hash(self.post_w2c_state_root, "post_w2c_state_root")
        for name, value in (
            ("pre_w2c_revision", self.pre_w2c_revision),
            ("post_w2c_revision", self.post_w2c_revision),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative int")
        if self.post_w2c_state_root == self.pre_w2c_state_root:
            if self.post_w2c_revision != self.pre_w2c_revision:
                raise ValueError(
                    "an unchanged process state root cannot carry a changed revision"
                )
        elif self.post_w2c_revision != self.pre_w2c_revision + 1:
            raise ValueError(
                "one aggregate process installation increments the revision by one"
            )
        object.__setattr__(
            self,
            "expectation_root",
            leaf_hash(
                _CHECKPOINT_DOMAIN,
                {
                    "pre_w2c_state_root": self.pre_w2c_state_root,
                    "pre_w2c_revision": self.pre_w2c_revision,
                    "post_w2c_state_root": self.post_w2c_state_root,
                    "post_w2c_revision": self.post_w2c_revision,
                },
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedTransitionOutcomeBodies:
    """The actual checked W2C bodies of one plan-bound transition wave."""

    transition_context: FinlandStructuralReplaceTransitionContext
    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation
    attempt_population: FinlandReplaceAttemptPopulation
    member_effect_population: FinlandAmendmentMemberEffectPopulation
    consumer_result: (
        FinlandStructuralReplaceConsumerAccount | FinlandStructuralReplaceConsumerBlocked
    )
    initial_snapshot: ImmutableIRStateSnapshot
    final_private_fold_snapshot: ImmutableIRStateSnapshot | None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.transition_context) is not FinlandStructuralReplaceTransitionContext:
            raise TypeError("transition_context must be exactly typed")
        if (
            type(self.checked_population)
            is not FinlandCheckedStructuralReplaceTransitionPopulation
        ):
            raise TypeError("checked_population must be exactly typed")
        if type(self.attempt_population) is not FinlandReplaceAttemptPopulation:
            raise TypeError("attempt_population must be exactly typed")
        if type(self.member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
            raise TypeError("member_effect_population must be exactly typed")
        if type(self.consumer_result) not in {
            FinlandStructuralReplaceConsumerAccount,
            FinlandStructuralReplaceConsumerBlocked,
        }:
            raise TypeError("consumer_result is outside the closed consumer union")
        if type(self.initial_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("initial_snapshot must be an exact ImmutableIRStateSnapshot")
        if self.final_private_fold_snapshot is not None and (
            type(self.final_private_fold_snapshot) is not ImmutableIRStateSnapshot
        ):
            raise TypeError("final_private_fold_snapshot must be immutable or None")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedTransitionHistoryIngressInput:
    """Every actual body one process frame supplies to adaptation and checking."""

    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan
    transition_bodies: FinlandCheckedTransitionOutcomeBodies | None
    checkpoint: HistoryIngressProcessCheckpointExpectation

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
            raise TypeError("checked_handoff must be exactly typed")
        if type(self.checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
            raise TypeError("checked_plan must be exactly typed")
        if self.transition_bodies is not None and (
            type(self.transition_bodies) is not FinlandCheckedTransitionOutcomeBodies
        ):
            raise TypeError("transition_bodies must be exactly typed or None")
        if type(self.checkpoint) is not HistoryIngressProcessCheckpointExpectation:
            raise TypeError("checkpoint must be exactly typed")


def produced_plan_requires_transition_bodies(
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> bool:
    """Whether the checked plan produced at least one member (W2C must run)."""

    if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
        raise TypeError("checked_plan must be exactly typed")
    product = checked_plan.product
    return type(product) is Produced and bool(product.plan.members)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandPlanOccurrenceIdentity:
    """Joins one compiled occurrence, its W2B relation and its plan member.

    Both fields are independent identity values and both participate in the
    join; their order carries meaning, so this is a named carrier rather than
    a positional pair (``AGENTS.md`` 1.9, ``PY-110``).
    """

    occurrence_id: str
    replace_action_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _IndexedPlanMember:
    """One produced plan member with the index that selects its W2C outcome."""

    member_index: int
    member: FinlandActualEnactedFixedDatePlanMember


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _JoinedOutcome:
    """The checked disposition and computation of one plan member."""

    disposition: FinlandStructuralReplaceDisposition
    computation: FinlandStructuralReplaceTransitionComputation


def _compiled_occurrences_by_identity(
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> dict[FinlandPlanOccurrenceIdentity, FinlandCompiledExactSectionReplaceOccurrence]:
    occurrences: dict[
        FinlandPlanOccurrenceIdentity, FinlandCompiledExactSectionReplaceOccurrence
    ] = {}
    for terminal in checked_handoff.account.member_terminals:
        if type(terminal) is not CompiledExactSectionReplace:
            continue
        occurrence = terminal.occurrence
        key = FinlandPlanOccurrenceIdentity(
            occurrence_id=occurrence.occurrence_id,
            replace_action_root=occurrence.construction.replace_action_root,
        )
        if key in occurrences:
            raise ValueError("checked W2A account carries a duplicate positive occurrence")
        occurrences[key] = occurrence
    return occurrences


def _relations_by_identity(
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> dict[FinlandPlanOccurrenceIdentity, FinlandActualEnactedFixedDateOccurrenceRelation]:
    relations: dict[
        FinlandPlanOccurrenceIdentity, FinlandActualEnactedFixedDateOccurrenceRelation
    ] = {}
    for relation in checked_plan.closed_input.relations:
        key = FinlandPlanOccurrenceIdentity(
            occurrence_id=relation.terminal.occurrence_id,
            replace_action_root=relation.terminal.replace_action_root,
        )
        if key in relations:
            raise ValueError("checked W2B closed input carries a duplicate relation")
        relations[key] = relation
    return relations


def _plan_members_by_identity(
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> dict[FinlandPlanOccurrenceIdentity, _IndexedPlanMember]:
    product = checked_plan.product
    if type(product) is not Produced:
        return {}
    members: dict[FinlandPlanOccurrenceIdentity, _IndexedPlanMember] = {}
    for index, member in enumerate(product.plan.members):
        key = FinlandPlanOccurrenceIdentity(
            occurrence_id=member.occurrence_id,
            replace_action_root=member.replace_action_root,
        )
        if key in members:
            raise ValueError("checked W2B plan carries a duplicate member")
        members[key] = _IndexedPlanMember(member_index=index, member=member)
    return members


def _outer_result_reason(
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
) -> str:
    product = checked_plan.product
    if type(product) is PlanUnavailable or type(product) is PlanContradicted:
        return product.account.result_reason.value
    raise ValueError("outer result reason exists only for a non-produced plan")


def _section_path(
    write_region_path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    if type(write_region_path) is not tuple or not write_region_path:
        raise ValueError("write region path must be a non-empty canonical path")
    for index, step in enumerate(write_region_path):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"write region path step {index} must be an exact pair")
        kind, label = step
        if (
            type(kind) is not str
            or type(label) is not str
            or not kind.strip()
            or kind != kind.strip()
            or label != label.strip()
        ):
            raise ValueError(
                f"write region path step {index} must be canonical kind/label text"
            )
    return write_region_path


def _node_key(node: IRNode) -> tuple[str, str]:
    if type(node) is not IRNode or type(node.kind) is not IRNodeKind:
        raise TypeError("checked traversal admits only exact IRNode values")
    if node.label is None:
        return node.kind.value, ""
    if type(node.label) is not str:
        raise TypeError("checked traversal node label must be str or None")
    return node.kind.value, node.label


def _traverse_checked_legal_path(
    tree: IRNode,
    path: tuple[tuple[str, str], ...],
) -> IRNode:
    """Traverse one checked legal path without binding, aliases, or fallback."""

    if type(tree) is not IRNode:
        raise TypeError("checked traversal root must be exactly IRNode")
    canonical_path = _section_path(path)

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
            raise ValueError(
                "checked legal path must traverse to exactly one node; "
                f"step={step!r} matches={len(matches)}"
            )
        current = matches[0]
    return current


def _disposition_for_member(
    bodies: FinlandCheckedTransitionOutcomeBodies,
    member_index: int,
    member: FinlandActualEnactedFixedDatePlanMember,
) -> _JoinedOutcome:
    dispositions = bodies.consumer_result.dispositions
    computations = bodies.checked_population.population.computations
    if member_index >= len(dispositions) or member_index >= len(computations):
        raise ValueError("produced plan member lacks its W2C disposition")
    disposition = dispositions[member_index]
    computation = computations[member_index]
    if disposition.subject.plan_member != member:
        raise ValueError("W2C disposition does not join the produced plan member")
    if computation.subject != disposition.subject:
        raise ValueError("W2C computation does not join its disposition subject")
    return _JoinedOutcome(disposition=disposition, computation=computation)


def _check_landed_content(
    *,
    disposition: ReplaceSuccessorInput,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandActualEnactedFixedDatePlanMember,
) -> tuple[tuple[str, str], ...]:
    """FI-5 content-sufficiency gate; returns the exact canonical path."""

    subject = computation.subject
    path = disposition.resolved_target_path
    if (
        path != tuple(subject.target.address.path)
        or path != tuple(member.write_region.address.path)
    ):
        raise ValueError("applied disposition path does not equal the checked target")
    returned = computation.returned_snapshot
    witness = computation.live_witness
    if returned is None or witness is None:
        raise ValueError("applied computation lacks its returned snapshot or witness")
    if witness.canonical_legal_path != path:
        raise ValueError("live witness canonical path does not equal the checked target")
    afterstate = returned.to_ir_node()
    traversed = ImmutableIRStateSnapshot(
        exclusively_owned_root=_traverse_checked_legal_path(afterstate, path)
    )
    if traversed != disposition.landed_section:
        raise ValueError("detached landed section does not equal the traversed afterstate node")
    if traversed != subject.payload_snapshot:
        raise ValueError("detached landed section does not equal the compiled payload")
    if attrs_inclusive_payload_value_root(traversed.to_ir_node()) != subject.payload_value_root:
        raise ValueError("landed section attrs-inclusive root does not equal the payload root")
    if (
        returned.snapshot_root != disposition.checked_postcondition_root
        or returned.snapshot_root != computation.result.outcome.after_state_root
    ):
        raise ValueError("returned afterstate root does not equal the checked postcondition")
    return path


def _committed_terminal(
    *,
    disposition: ReplaceSuccessorInput,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandActualEnactedFixedDatePlanMember,
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
    plan_value_root: str,
) -> TimelineCommittedVersionInput:
    path = _check_landed_content(
        disposition=disposition,
        computation=computation,
        member=member,
    )
    outcome = computation.result.outcome
    returned = computation.returned_snapshot
    if returned is None:
        raise ValueError("applied computation lacks its returned snapshot")
    return TimelineCommittedVersionInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=_K.REPLACE_SUCCESSOR_INPUT,
        input_unit_ref=occurrence.occurrence_id,
        input_owner_ref=occurrence.construction.replace_action_root,
        compiled_occurrence_root=occurrence.occurrence_id,
        plan_value_root=plan_value_root,
        plan_member_ref=member.member_ref,
        checked_transition_outcome_root=disposition.outcome_root,
        transition_check_root=disposition.transition_check_root,
        disposition_root=disposition.disposition_root,
        affecting_work_id=member.affecting_work_id,
        affected_work_id=member.affected_work_id,
        resolved_target_path=path,
        transition_instant=disposition.transition_instant,
        state_revision=outcome.state_revision,
        source_member_order=member.source_member_order,
        landed_section=disposition.landed_section,
        checked_postcondition_root=disposition.checked_postcondition_root,
        returned_afterstate_root=returned.snapshot_root,
        source_expiry=_landed_section_source_expiry(disposition.landed_section),
    )


def _landed_section_source_expiry(
    landed_section: ImmutableIRStateSnapshot,
) -> str:
    """Derive the landed section's own whole-law expiry, when stated.

    The checked contribution's temporal footprint is part of the landed
    section, not an amendment-level guess.  The canonical whole-law parser
    owns the source interpretation; this helper only converts its inclusive
    last-valid day to the kernel's exclusive ``expires`` cutoff.
    """

    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.statute_validity import expires_on_from_valid_until
    from lawvm.finland.metadata import (
        _normalize_fi_parse_text,
        parse_whole_law_validity,
    )

    text = irnode_to_text(landed_section.to_ir_node())
    parsed = parse_whole_law_validity(_normalize_fi_parse_text(text))
    if parsed is None or parsed.valid_until is None:
        return ""
    return expires_on_from_valid_until(parsed.valid_until).isoformat()


def _benign_terminal(
    *,
    disposition: ReplaceBenignHeadPreserved,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandActualEnactedFixedDatePlanMember,
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
    plan_value_root: str,
) -> TimelineBenignNoWriteInput:
    outcome = computation.result.outcome
    path = tuple(computation.subject.target.address.path)
    if path != tuple(member.write_region.address.path):
        raise ValueError("benign disposition target does not equal the plan write region")
    return TimelineBenignNoWriteInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=_K.REPLACE_BENIGN_HEAD_PRESERVED,
        input_unit_ref=occurrence.occurrence_id,
        input_owner_ref=occurrence.construction.replace_action_root,
        compiled_occurrence_root=occurrence.occurrence_id,
        plan_value_root=plan_value_root,
        plan_member_ref=member.member_ref,
        checked_transition_outcome_root=disposition.outcome_root,
        transition_check_root=disposition.transition_check_root,
        disposition_root=disposition.disposition_root,
        idempotence_account_root=disposition.idempotence_account.account_root,
        affecting_work_id=member.affecting_work_id,
        affected_work_id=member.affected_work_id,
        resolved_target_path=path,
        transition_instant=disposition.transition_instant,
        state_revision=outcome.state_revision,
        source_member_order=member.source_member_order,
    )


_NEGATIVE_DISPOSITION_KINDS: dict[type, TimelineHistoryInputSourceTerminalKind] = {
    ReplaceRejectedAttempt: _K.REPLACE_ATTEMPT_REJECTED,
    ReplaceWithheldAttempt: _K.REPLACE_ATTEMPT_WITHHELD,
    ReplaceUnavailableAttempt: _K.REPLACE_ATTEMPT_UNAVAILABLE,
    ReplaceContradictedAttempt: _K.REPLACE_ATTEMPT_CONTRADICTED,
}


def _negative_terminal(
    *,
    disposition: FinlandStructuralReplaceDisposition,
    computation: FinlandStructuralReplaceTransitionComputation,
    member: FinlandActualEnactedFixedDatePlanMember,
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
) -> TimelineRequiredEffectUnresolvedInput:
    kind = _NEGATIVE_DISPOSITION_KINDS.get(type(disposition))
    if kind is None:
        raise TypeError("disposition is outside the four negative species")
    unresolved = disposition.unresolved
    if unresolved is None or unresolved != computation.result.unresolved:
        raise ValueError("negative disposition does not retain the checked unresolved effect")
    path = tuple(computation.subject.target.address.path)
    if path != tuple(member.write_region.address.path):
        raise ValueError("negative disposition target does not equal the plan write region")
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=kind,
        input_unit_ref=occurrence.occurrence_id,
        input_owner_ref=occurrence.construction.replace_action_root,
        source_member_order=member.source_member_order,
        affected_work_id=member.affected_work_id,
        affecting_work_id=member.affecting_work_id,
        compiled_occurrence_root=occurrence.occurrence_id,
        plan_member_ref=member.member_ref,
        checked_transition_outcome_root=disposition.outcome_root,
        outer_result_reason=None,
        upstream_unresolved_root=unresolved.unresolved_root,
        scope=ExactInfluenceScope(
            write_region=path,
            dependency_paths=unresolved.dependency_paths,
        ),
        activation=KnownEffectiveInstant(value=disposition.transition_instant),
        reason_codes=unresolved.reason_codes,
    )


def _outer_blocked_terminal(
    *,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    included: IncludedFixedDateOccurrence,
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
) -> TimelineRequiredEffectUnresolvedInput:
    reason = _outer_result_reason(checked_plan)
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
        input_unit_ref=included.occurrence_id,
        input_owner_ref=included.replace_action_root,
        source_member_order=included.source_member_order,
        affected_work_id=included.affected_work_id,
        affecting_work_id=included.affecting_work_id,
        compiled_occurrence_root=occurrence.occurrence_id,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason=reason,
        upstream_unresolved_root=relation.relation_root,
        scope=ExactInfluenceScope(
            write_region=_section_path(tuple(included.write_region.address.path)),
            dependency_paths=(),
        ),
        activation=UnknownEffectiveInstant(),
        reason_codes=(reason,),
    )


_PLAN_CLOSURE_NEGATIVE_KINDS: dict[type, TimelineHistoryInputSourceTerminalKind] = {
    UnavailableFixedDateFact: _K.UNAVAILABLE_FIXED_DATE_FACT,
    ContradictedFixedDateFact: _K.CONTRADICTED_FIXED_DATE_FACT,
    InvalidBoundaryInput: _K.INVALID_BOUNDARY_INPUT,
}


def _plan_closure_negative_terminal(
    *,
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    row: FinlandActualEnactedFixedDateInputCrosswalkRow,
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
) -> TimelineRequiredEffectUnresolvedInput:
    kind = _PLAN_CLOSURE_NEGATIVE_KINDS.get(type(relation.terminal))
    if kind is None:
        raise TypeError("relation terminal is outside the plan-closure negative species")
    if row.source_member_order is None:
        raise ValueError("positive crosswalk row lacks its source member order")
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=kind,
        input_unit_ref=row.input_ref,
        input_owner_ref=relation.terminal.replace_action_root,
        source_member_order=row.source_member_order,
        affected_work_id=occurrence.construction.affected_work_id,
        affecting_work_id=occurrence.source.request.affecting_work_id,
        compiled_occurrence_root=occurrence.occurrence_id,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason=None,
        upstream_unresolved_root=relation.relation_root,
        scope=ExactInfluenceScope(
            write_region=_section_path(tuple(occurrence.construction.target.address.path)),
            dependency_paths=(),
        ),
        activation=UnknownEffectiveInstant(),
        reason_codes=(kind.value,),
    )


_EXCLUSION_KINDS: dict[type, TimelineHistoryInputSourceTerminalKind] = {
    ExcludedHistoryDomain: _K.EXCLUDED_HISTORY_DOMAIN,
    ExcludedApplicability: _K.EXCLUDED_APPLICABILITY,
}


def _exclusion_terminal(
    *,
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    row: FinlandActualEnactedFixedDateInputCrosswalkRow,
    occurrence: FinlandCompiledExactSectionReplaceOccurrence,
) -> TimelineProvedExclusionInput:
    kind = _EXCLUSION_KINDS.get(type(relation.terminal))
    if kind is None:
        raise TypeError("relation terminal is outside the exclusion species")
    if row.source_member_order is None:
        raise ValueError("positive crosswalk row lacks its source member order")
    return TimelineProvedExclusionInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=kind,
        input_unit_ref=row.input_ref,
        input_owner_ref=relation.terminal.replace_action_root,
        compiled_occurrence_root=occurrence.occurrence_id,
        exclusion_relation_root=relation.relation_root,
        affecting_work_id=occurrence.source.request.affecting_work_id,
        affected_work_id=occurrence.construction.affected_work_id,
        source_member_order=row.source_member_order,
    )


def _unknown_unit_terminal(
    *,
    kind: TimelineHistoryInputSourceTerminalKind,
    input_unit_ref: str,
    input_owner_ref: str | None,
    source_member_order: int | None,
    affecting_work_id: str,
    affected_work_id: str,
    upstream_unresolved_root: str,
    reason_code: str,
) -> TimelineRequiredEffectUnresolvedInput:
    scope: TimelineInfluenceScope = UnknownInfluenceScope()
    activation: TimelineEffectiveInstantActivation = UnknownEffectiveInstant()
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=kind,
        input_unit_ref=input_unit_ref,
        input_owner_ref=input_owner_ref,
        source_member_order=source_member_order,
        affected_work_id=affected_work_id,
        affecting_work_id=affecting_work_id,
        compiled_occurrence_root=None,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason=None,
        upstream_unresolved_root=upstream_unresolved_root,
        scope=scope,
        activation=activation,
        reason_codes=(reason_code,),
    )


def _closure_residual_terminal(
    *,
    residual: FinlandActualEnactedFixedDateClosureResidual,
    affecting_work_id: str,
    affected_work_id: str,
) -> TimelineRequiredEffectUnresolvedInput:
    return _unknown_unit_terminal(
        kind=_K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
        input_unit_ref=residual.witness_commitment_root,
        input_owner_ref=None,
        source_member_order=None,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        upstream_unresolved_root=residual.witness_commitment_root,
        reason_code=residual.reason_code.value,
    )


def _require_transition_bodies_join(
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
) -> FinlandCheckedTransitionOutcomeBodies | None:
    bodies = ingress.transition_bodies
    required = produced_plan_requires_transition_bodies(ingress.checked_plan)
    if required and bodies is None:
        raise ValueError("a produced plan with members requires the checked W2C bodies")
    if not required and bodies is not None:
        raise ValueError("W2C bodies were supplied for a plan that produced no member")
    if bodies is None:
        return None
    if bodies.transition_context.checked_plan != ingress.checked_plan:
        raise ValueError("W2C transition context does not join the checked plan")
    if bodies.consumer_result.checked_population != bodies.checked_population:
        raise ValueError("consumer result does not retain the checked population")
    product = ingress.checked_plan.product
    if type(product) is not Produced:
        raise ValueError("W2C bodies require a Produced checked plan")
    population = bodies.checked_population.population
    member_total = len(product.plan.members)
    if (
        len(population.computations) != member_total
        or len(bodies.consumer_result.dispositions) != member_total
        or population.coverage_total != member_total
    ):
        raise ValueError("W2C population is not member-total; the account-only projection is not proved empty")
    if bodies.checked_population.population.affected_work_id != (
        ingress.checked_handoff.account.source_population.request.affected_work_id
    ):
        raise ValueError("W2C population affected work does not join the W2A request")
    return bodies


def _source_account_roots(
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput,
    bodies: FinlandCheckedTransitionOutcomeBodies | None,
) -> TimelineCheckedTransitionSourceAccountRoots:
    product = ingress.checked_plan.product
    plan_value_root = product.plan.plan_value_root if type(product) is Produced else None
    transition_root = None
    disposition_root = None
    if bodies is not None:
        transition_root = bodies.checked_population.checked_root
        consumer = bodies.consumer_result
        if type(consumer) is FinlandStructuralReplaceConsumerAccount:
            disposition_root = consumer.account_root
        elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
            disposition_root = consumer.blocked_root
        else:
            raise TypeError("consumer result is outside the closed consumer union")
    return TimelineCheckedTransitionSourceAccountRoots(
        checked_input_account_root=ingress.checked_handoff.account.account_root,
        checked_closure_root=ingress.checked_plan.closed_input.closed_input_root,
        checked_plan_account_root=product.account.account_root,
        plan_value_root=plan_value_root,
        checked_transition_root=transition_root,
        checked_disposition_root=disposition_root,
    )


def adapt_finland_checked_transitions_to_history_input(
    ingress: FinlandCheckedTransitionHistoryIngressInput,
) -> TimelineCheckedTransitionHistoryInputAccount:
    """Adapt the supplied checked bodies into one Core-neutral account.

    One terminal per W2A crosswalk row (member stage) and per W2B closure
    residual, W2A upstream residual, and W2C account-only residual (residual
    stage; the last is proved empty by the member-total W2C population).
    Malformed bodies and broken joins raise; they never become terminals.
    """

    if type(ingress) is not FinlandCheckedTransitionHistoryIngressInput:
        raise TypeError("adaptation requires an exact FinlandCheckedTransitionHistoryIngressInput")
    bodies = _require_transition_bodies_join(ingress=ingress)
    checked_plan = ingress.checked_plan
    checked_handoff = ingress.checked_handoff
    request = checked_handoff.account.source_population.request
    affecting_work_id = request.affecting_work_id
    affected_work_id = request.affected_work_id
    occurrences = _compiled_occurrences_by_identity(checked_handoff)
    relations = _relations_by_identity(checked_plan)
    plan_members = _plan_members_by_identity(checked_plan)
    product = checked_plan.product
    plan_value_root = product.plan.plan_value_root if type(product) is Produced else None
    member_terminals: list[TimelineHistoryInputTerminal] = []
    residual_terminals: list[TimelineHistoryInputTerminal] = []
    joined_members = 0
    for row in checked_plan.closed_input.input_crosswalk:
        owner = row.owner_kind
        if owner is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE:
            if row.owner_ref is None:
                raise ValueError("positive crosswalk row lacks its action root")
            key = FinlandPlanOccurrenceIdentity(
                occurrence_id=row.input_ref,
                replace_action_root=row.owner_ref,
            )
            relation = relations.get(key)
            occurrence = occurrences.get(key)
            if relation is None or occurrence is None:
                raise ValueError("positive crosswalk row does not join a relation and occurrence")
            terminal = relation.terminal
            if type(terminal) is IncludedFixedDateOccurrence:
                planned = plan_members.get(key)
                if planned is None:
                    member_terminals.append(
                        _outer_blocked_terminal(
                            checked_plan=checked_plan,
                            included=terminal,
                            relation=relation,
                            occurrence=occurrence,
                        )
                    )
                    continue
                if bodies is None or plan_value_root is None:
                    raise ValueError("produced plan member lacks the W2C bodies")
                member = planned.member
                joined = _disposition_for_member(
                    bodies, planned.member_index, member
                )
                disposition = joined.disposition
                computation = joined.computation
                joined_members += 1
                if type(disposition) is ReplaceSuccessorInput:
                    member_terminals.append(
                        _committed_terminal(
                            disposition=disposition,
                            computation=computation,
                            member=member,
                            occurrence=occurrence,
                            plan_value_root=plan_value_root,
                        )
                    )
                elif type(disposition) is ReplaceBenignHeadPreserved:
                    member_terminals.append(
                        _benign_terminal(
                            disposition=disposition,
                            computation=computation,
                            member=member,
                            occurrence=occurrence,
                            plan_value_root=plan_value_root,
                        )
                    )
                else:
                    member_terminals.append(
                        _negative_terminal(
                            disposition=disposition,
                            computation=computation,
                            member=member,
                            occurrence=occurrence,
                        )
                    )
            elif type(terminal) in _EXCLUSION_KINDS:
                member_terminals.append(
                    _exclusion_terminal(relation=relation, row=row, occurrence=occurrence)
                )
            elif type(terminal) in _PLAN_CLOSURE_NEGATIVE_KINDS:
                member_terminals.append(
                    _plan_closure_negative_terminal(
                        relation=relation, row=row, occurrence=occurrence
                    )
                )
            else:
                raise TypeError("W2B relation terminal is outside the closed terminal union")
        elif owner is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER:
            if row.owner_ref is None:
                raise ValueError("non-positive crosswalk row lacks its owner reference")
            member_terminals.append(
                _unknown_unit_terminal(
                    kind=_K.W2A_NON_POSITIVE_MEMBER,
                    input_unit_ref=row.input_ref,
                    input_owner_ref=row.owner_ref,
                    source_member_order=row.source_member_order,
                    affecting_work_id=affecting_work_id,
                    affected_work_id=affected_work_id,
                    upstream_unresolved_root=row.owner_ref,
                    reason_code=owner.value,
                )
            )
        elif owner is FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT:
            member_terminals.append(
                _unknown_unit_terminal(
                    kind=_K.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
                    input_unit_ref=row.input_ref,
                    input_owner_ref=None,
                    source_member_order=None,
                    affecting_work_id=affecting_work_id,
                    affected_work_id=affected_work_id,
                    upstream_unresolved_root=row.input_ref,
                    reason_code=owner.value,
                )
            )
        elif owner is FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL:
            residual_terminals.append(
                _unknown_unit_terminal(
                    kind=_K.W2A_UPSTREAM_RESIDUAL,
                    input_unit_ref=row.input_ref,
                    input_owner_ref=None,
                    source_member_order=None,
                    affecting_work_id=affecting_work_id,
                    affected_work_id=affected_work_id,
                    upstream_unresolved_root=row.input_ref,
                    reason_code=owner.value,
                )
            )
        elif owner is FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT:
            residual_terminals.append(
                _unknown_unit_terminal(
                    kind=_K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
                    input_unit_ref=row.input_ref,
                    input_owner_ref=None,
                    source_member_order=None,
                    affecting_work_id=affecting_work_id,
                    affected_work_id=affected_work_id,
                    upstream_unresolved_root=row.input_ref,
                    reason_code=owner.value,
                )
            )
        else:
            raise TypeError("crosswalk owner kind is outside the closed owner union")
    if joined_members != len(plan_members):
        raise ValueError("every produced plan member must join exactly one crosswalk row")
    for residual in checked_plan.closed_input.residuals:
        residual_terminals.append(
            _closure_residual_terminal(
                residual=residual,
                affecting_work_id=affecting_work_id,
                affected_work_id=affected_work_id,
            )
        )
    # The W2C account-only transition residual projection is proved empty by
    # the member-total population join above; the arm stays declared with
    # cardinality zero rather than omitted.
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        member_terminals=tuple(member_terminals),
        account_residual_terminals=tuple(residual_terminals),
        source_account_roots=_source_account_roots(ingress=ingress, bodies=bodies),
    )


_SOURCE_COMPILATION_HISTORY_ACCOUNT_SCHEMA_V2 = (
    "timeline.checked_transition_history_input_account.internal.v2"
)


def _empty_source_compilation_counted_overflow() -> (
    TimelineSourceCompilationCountedOverflow
):
    return TimelineSourceCompilationCountedOverflow(
        original_overflow_root=None,
        omitted_count=0,
        omitted_digest=None,
    )


def _source_compilation_counted_overflow_from_denominator(
    *,
    denominator: "SourceExpressionDenominatorAccount",
    category: "SourceExpressionOverflowCategory",
) -> TimelineSourceCompilationCountedOverflow:
    from lawvm.finland.parser_operation_partition import (
        is_source_expression_overflow_category,
    )

    if not is_source_expression_overflow_category(category):
        raise TypeError("source-compilation overflow category must be exactly typed")
    selected = None
    for overflow in denominator.overflows:
        if overflow.category is category:
            if selected is not None:
                raise ValueError(
                    f"denominator overflow category {category.value!r} occurs more than once"
                )
            selected = overflow
    if selected is None:
        return _empty_source_compilation_counted_overflow()
    return TimelineSourceCompilationCountedOverflow(
        original_overflow_root=selected.root,
        omitted_count=selected.omitted_count,
        omitted_digest=selected.omitted_digest,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSourceCompilationNegativeUnitSpec:
    """One source-compilation unresolved unit reconstructed from original bodies."""

    source_unit_root: str
    eligibility_terminal_root: str
    source_member_order: int | None
    represented_unit_count: int
    upstream_negative_root: str
    reason_code: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSourceCompilationHistoryAccountPair:
    """Independently reconstructed expected account plus adapter proposed account."""

    expected_account: TimelineCheckedTransitionHistoryInputAccount | None
    proposed_account: TimelineCheckedTransitionHistoryInputAccount | None


def _source_compilation_unresolved_terminal_from_parts(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    source_unit_root: str,
    source_member_order: int | None,
    upstream_negative_root: str,
    reason_code: str,
) -> TimelineRequiredEffectUnresolvedInput:
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        source_terminal_kind=(
            TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        ),
        input_unit_ref=source_unit_root,
        input_owner_ref=eligibility_account.account_root,
        source_member_order=source_member_order,
        affected_work_id=eligibility_account.affected_work_id,
        affecting_work_id=eligibility_account.affecting_work_id,
        compiled_occurrence_root=None,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason=reason_code,
        upstream_unresolved_root=upstream_negative_root,
        scope=UnknownInfluenceScope(),
        activation=UnknownEffectiveInstant(),
        reason_codes=(reason_code,),
    )


def _require_source_compilation_join(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    receiving_relation: "FinlandParserDenominatorReceivingRelation",
    acquired_source_bytes: bytes,
    denominator: "SourceExpressionDenominatorAccount",
) -> str:
    from lawvm.finland.parser_operation_partition import (
        is_source_expression_denominator_account,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        FinlandExactWholeSectionReplaceEligibilityAccount,
    )
    from lawvm.finland.parser_denominator_receiving import (
        FinlandParserDenominatorReceivingRelation,
    )

    if type(eligibility_account) is not FinlandExactWholeSectionReplaceEligibilityAccount:
        raise TypeError("source-compilation adaptation requires the exact eligibility account")
    if type(receiving_relation) is not FinlandParserDenominatorReceivingRelation:
        raise TypeError("source-compilation adaptation requires the exact receiving relation")
    if type(acquired_source_bytes) is not bytes:
        raise TypeError("source-compilation adaptation requires exact acquired source bytes")
    if not is_source_expression_denominator_account(denominator):
        raise TypeError("source-compilation adaptation requires the exact denominator account")
    if (
        eligibility_account.denominator_account_root != denominator.account_root
        or eligibility_account.receiving_relation_root != receiving_relation.relation_root
        or eligibility_account.affecting_work_id != receiving_relation.affecting_work_id
        or eligibility_account.affected_work_id != receiving_relation.affected_work_id
    ):
        raise ValueError(
            "source-compilation adaptation lost the eligibility/receiving/denominator join"
        )
    acquired_revision_root = (
        "sha256:" + hashlib.sha256(acquired_source_bytes).hexdigest()
    )
    expected_acquired = "sha256:" + receiving_relation.source_xml_hash
    if acquired_revision_root != expected_acquired:
        raise ValueError(
            "source-compilation acquired revision differs from receiving XML hash"
        )
    return acquired_revision_root


def _eligibility_source_negative_unit_specs(
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    *,
    denominator: "SourceExpressionDenominatorAccount",
) -> tuple[FinlandSourceCompilationNegativeUnitSpec, ...]:
    from lawvm.finland.parser_denominator_eligibility import (
        ExactWholeSectionReplaceEligibilityContradicted,
        ExactWholeSectionReplaceEligibilityInvalid,
        ExactWholeSectionReplaceEligibilityUnavailable,
    )
    from lawvm.finland.parser_operation_partition_check import (
        eligibility_population_forwards_to_outside_ordinary,
        eligibility_population_forwards_with_expression_overflow,
    )

    if (
        eligibility_population_forwards_to_outside_ordinary(
            denominator=denominator,
            eligibility_account=eligibility_account,
        )
        or eligibility_population_forwards_with_expression_overflow(
            denominator=denominator,
            eligibility_account=eligibility_account,
        )
    ):
        # The canonical partition owner forwards this complete population to
        # the incumbent ordinary stream. Its unavailable terminals are not
        # unresolved required-effect influence; minting them would contradict
        # the owner that already decided the population.
        return ()

    specs: list[FinlandSourceCompilationNegativeUnitSpec] = []
    for terminal in eligibility_account.terminals:
        if type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable:
            reason_code = f"eligibility_unavailable:{terminal.reason.value}"
        elif type(terminal) is ExactWholeSectionReplaceEligibilityContradicted:
            reason_code = f"eligibility_contradicted:{terminal.reason.value}"
        elif type(terminal) is ExactWholeSectionReplaceEligibilityInvalid:
            reason_code = f"eligibility_invalid:{terminal.reason.value}"
        else:
            # Outside and Eligible stay on their ordinary/checked owners here.
            continue
        specs.append(
            FinlandSourceCompilationNegativeUnitSpec(
                source_unit_root=terminal.source_unit_root,
                eligibility_terminal_root=terminal.terminal_root,
                source_member_order=terminal.source_order,
                represented_unit_count=terminal.unit_count,
                upstream_negative_root=terminal.terminal_root,
                reason_code=reason_code,
            )
        )
    return tuple(specs)


def _eligible_pre_occurrence_block_unit_specs(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    blocked_upstream_root: str,
    reason_code: str,
) -> tuple[FinlandSourceCompilationNegativeUnitSpec, ...]:
    from lawvm.finland.parser_denominator_eligibility import (
        EligibleExactWholeSectionReplace,
    )

    if type(blocked_upstream_root) is not str or not blocked_upstream_root.startswith(
        "sha256:"
    ):
        raise TypeError(
            "eligible pre-occurrence block requires an exact blocked upstream root"
        )
    if type(reason_code) is not str or not reason_code.strip():
        raise ValueError("eligible pre-occurrence block requires a non-empty reason")
    specs: list[FinlandSourceCompilationNegativeUnitSpec] = []
    for terminal in eligibility_account.terminals:
        if type(terminal) is not EligibleExactWholeSectionReplace:
            continue
        specs.append(
            FinlandSourceCompilationNegativeUnitSpec(
                source_unit_root=terminal.source_unit_root,
                eligibility_terminal_root=terminal.terminal_root,
                source_member_order=terminal.source_order,
                represented_unit_count=terminal.unit_count,
                # Physically blocked eligible units must not pretend the
                # eligibility terminal itself was the negative result.
                upstream_negative_root=blocked_upstream_root,
                reason_code=reason_code,
            )
        )
    return tuple(specs)


def rebuild_finland_source_compilation_history_input(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    receiving_relation: "FinlandParserDenominatorReceivingRelation",
    acquired_source_bytes: bytes,
    denominator: "SourceExpressionDenominatorAccount",
    unit_specs: tuple[FinlandSourceCompilationNegativeUnitSpec, ...],
) -> TimelineCheckedTransitionHistoryInputAccount | None:
    """Independently reconstruct source-compilation history from original bodies.

    This is the FI original-binding reconstruction. Adapter returns are checked
    against it; Core grammar alone cannot establish the upstream join.
    """

    from lawvm.finland.parser_operation_partition import (
        SOURCE_EXPRESSION_OVERFLOW_CATEGORY_ACTIONS,
        SOURCE_EXPRESSION_OVERFLOW_CATEGORY_EXPRESSIONS,
        SOURCE_EXPRESSION_OVERFLOW_CATEGORY_RESIDUALS,
    )

    acquired_revision_root = _require_source_compilation_join(
        eligibility_account=eligibility_account,
        receiving_relation=receiving_relation,
        acquired_source_bytes=acquired_source_bytes,
        denominator=denominator,
    )
    if type(unit_specs) is not tuple:
        raise TypeError("source-compilation unit specs must be an exact tuple")
    if not unit_specs:
        return None

    member_terminals: list[TimelineHistoryInputTerminal] = []
    unit_rows: list[TimelineSourceCompilationUnitRow] = []
    seen_eligibility_roots: set[str] = set()
    for spec in unit_specs:
        if type(spec) is not FinlandSourceCompilationNegativeUnitSpec:
            raise TypeError(
                "source-compilation unit specs must be exact negative unit specs"
            )
        if spec.eligibility_terminal_root in seen_eligibility_roots:
            raise ValueError(
                "source-compilation unit specs repeat an eligibility terminal root"
            )
        seen_eligibility_roots.add(spec.eligibility_terminal_root)
        history_terminal = _source_compilation_unresolved_terminal_from_parts(
            eligibility_account=eligibility_account,
            source_unit_root=spec.source_unit_root,
            source_member_order=spec.source_member_order,
            upstream_negative_root=spec.upstream_negative_root,
            reason_code=spec.reason_code,
        )
        member_terminals.append(history_terminal)
        unit_rows.append(
            TimelineSourceCompilationUnitRow(
                source_unit_root=spec.source_unit_root,
                eligibility_terminal_root=spec.eligibility_terminal_root,
                represented_unit_count=spec.represented_unit_count,
                disposition=TimelineSourceCompilationSourceNegativeArm(
                    history_terminal_root=history_terminal.terminal_root,
                    upstream_negative_root=spec.upstream_negative_root,
                ),
            )
        )

    action_overflow = next(
        (
            overflow
            for overflow in eligibility_account.source_action_overflows
            if overflow.category is SOURCE_EXPRESSION_OVERFLOW_CATEGORY_ACTIONS
        ),
        None,
    )
    provenance = TimelineSourceCompilationProvenanceRoots(
        affecting_work_id=eligibility_account.affecting_work_id,
        affected_work_id=eligibility_account.affected_work_id,
        acquired_revision_root=acquired_revision_root,
        denominator_account_root=eligibility_account.denominator_account_root,
        receiving_relation_root=eligibility_account.receiving_relation_root,
        eligibility_account_root=eligibility_account.account_root,
        unit_rows=tuple(unit_rows),
        expression_overflow=_source_compilation_counted_overflow_from_denominator(
            denominator=denominator,
            category=SOURCE_EXPRESSION_OVERFLOW_CATEGORY_EXPRESSIONS,
        ),
        residual_overflow=_source_compilation_counted_overflow_from_denominator(
            denominator=denominator,
            category=SOURCE_EXPRESSION_OVERFLOW_CATEGORY_RESIDUALS,
        ),
        action_overflow=TimelineSourceCompilationActionOverflowMetadata(
            action_overflow_root=None if action_overflow is None else action_overflow.root
        ),
    )
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
        affecting_work_id=eligibility_account.affecting_work_id,
        affected_work_id=eligibility_account.affected_work_id,
        member_terminals=tuple(member_terminals),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=_SOURCE_COMPILATION_HISTORY_ACCOUNT_SCHEMA_V2,
    )


def rebuild_finland_source_compilation_eligibility_negatives_history_input(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    receiving_relation: "FinlandParserDenominatorReceivingRelation",
    acquired_source_bytes: bytes,
    denominator: "SourceExpressionDenominatorAccount",
) -> TimelineCheckedTransitionHistoryInputAccount | None:
    """Independently reconstruct Unavailable/Contradicted/Invalid history."""

    return rebuild_finland_source_compilation_history_input(
        eligibility_account=eligibility_account,
        receiving_relation=receiving_relation,
        acquired_source_bytes=acquired_source_bytes,
        denominator=denominator,
        unit_specs=_eligibility_source_negative_unit_specs(
            eligibility_account,
            denominator=denominator,
        ),
    )


def adapt_finland_source_compilation_eligibility_negatives_to_history_input(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    receiving_relation: "FinlandParserDenominatorReceivingRelation",
    acquired_source_bytes: bytes,
    denominator: "SourceExpressionDenominatorAccount",
) -> TimelineCheckedTransitionHistoryInputAccount | None:
    """Project Unavailable/Contradicted/Invalid eligibility into Core history.

    Outside-family terminals stay ordinary and are not converted into influence.
    Returns ``None`` when the eligibility account has no source-negative units.
    Acquired revision root is ``sha256:`` + digest of the acquired XML bytes.

    Process receivers must independently reconstruct via
    ``rebuild_finland_source_compilation_eligibility_negatives_history_input``
    and refuse altered adapter returns; this helper alone is not original-binding
    proof.
    """

    return rebuild_finland_source_compilation_eligibility_negatives_history_input(
        eligibility_account=eligibility_account,
        receiving_relation=receiving_relation,
        acquired_source_bytes=acquired_source_bytes,
        denominator=denominator,
    )


def rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    receiving_relation: "FinlandParserDenominatorReceivingRelation",
    acquired_source_bytes: bytes,
    denominator: "SourceExpressionDenominatorAccount",
    blocked_upstream_root: str,
    reason_code: str,
) -> TimelineCheckedTransitionHistoryInputAccount | None:
    """Independently reconstruct eligible pre-occurrence blocker history."""

    unit_specs = (
        *_eligibility_source_negative_unit_specs(
            eligibility_account,
            denominator=denominator,
        ),
        *_eligible_pre_occurrence_block_unit_specs(
            eligibility_account=eligibility_account,
            blocked_upstream_root=blocked_upstream_root,
            reason_code=reason_code,
        ),
    )
    return rebuild_finland_source_compilation_history_input(
        eligibility_account=eligibility_account,
        receiving_relation=receiving_relation,
        acquired_source_bytes=acquired_source_bytes,
        denominator=denominator,
        unit_specs=unit_specs,
    )


def adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input(
    *,
    eligibility_account: "FinlandExactWholeSectionReplaceEligibilityAccount",
    receiving_relation: "FinlandParserDenominatorReceivingRelation",
    acquired_source_bytes: bytes,
    denominator: "SourceExpressionDenominatorAccount",
    blocked_upstream_root: str,
    reason_code: str,
) -> TimelineCheckedTransitionHistoryInputAccount | None:
    """Project eligible units blocked before occurrence/plan into Core history.

    Retains eligibility negatives together with eligible pre-occurrence blockers
    under one closed provenance account. Eligible units that reach checked
    occurrence/plan stages stay on the checked owner instead.

    Process receivers must independently reconstruct via
    ``rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input``
    and refuse altered adapter returns.
    """

    return rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input(
        eligibility_account=eligibility_account,
        receiving_relation=receiving_relation,
        acquired_source_bytes=acquired_source_bytes,
        denominator=denominator,
        blocked_upstream_root=blocked_upstream_root,
        reason_code=reason_code,
    )


def parser_operation_partition_disagreement_upstream_root(
    disagreement: "ParserOperationPartitionDisagreement",
) -> str:
    """Stable upstream root for a partition refusal that blocks occurrence."""

    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionDisagreement,
    )

    if type(disagreement) is not ParserOperationPartitionDisagreement:
        raise TypeError(
            "partition disagreement upstream root requires the exact disagreement"
        )
    return leaf_hash(
        "fi.parser_operation_partition_disagreement.upstream.v1",
        {
            "findings": [
                {
                    "code": finding.code.value,
                    "subject": finding.subject,
                    "detail": finding.detail,
                }
                for finding in disagreement.findings
            ],
        },
    )


class FinlandParentSourceTerminalKind(Enum):
    """Observed disposition of one frozen parent-plan source slot."""

    CHECKED = "checked"
    ORDINARY = "ordinary"
    ZERO_OUTPUT = "zero_output"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"
    UNRESOLVED = "unresolved"


class FinlandParentReceivingFindingCode(Enum):
    """Closed reasons the private parent receiving relation cannot qualify."""

    POPULATION_CARDINALITY = "parent_source_population_cardinality"
    POPULATION_ORDER = "parent_source_population_order"
    SOURCE_TERMINAL_MISSING = "parent_source_terminal_missing"
    SOURCE_TERMINAL_UNRESOLVED = "parent_source_terminal_unresolved"
    SOURCE_PROCESS_JOIN = "parent_source_process_join"
    CHECKED_WAVE_DISAGREEMENT = "parent_checked_wave_disagreement"
    REPLAY_PROFILE_MISMATCH = "parent_replay_profile_mismatch"
    COMPOSITION_UNREPRESENTABLE = "parent_composition_unrepresentable"
    ORDINARY_PROOF_ABSENT = "parent_ordinary_proof_absent"
    COMPILER_INPUT_MEMBERSHIP = "parent_compiler_input_membership"
    COMPILER_INPUT_PREPARATION = "parent_compiler_input_preparation"
    COMPILER_CONTEXT = "parent_compiler_context"
    FINALIZATION_BODY_LOSS = "parent_finalization_body_loss"
    FINALIZATION_INSTALLATION = "parent_finalization_installation_mismatch"
    OUTSIDE_PROOF_ABSENT = "parent_outside_proof_absent"
    OUTSIDE_SELECTED_PARTICIPATION = "parent_outside_selected_participation"
    OUTSIDE_EMPTY_DENOMINATOR = "parent_outside_empty_denominator"
    OUTSIDE_CHECKED_PARTICIPATION = "parent_outside_checked_participation"
    OUTSIDE_MALFORMED_RESULT = "parent_outside_malformed_result"
    SELECTED_UNIT_PARTITION = "parent_selected_unit_partition"
    INVOCATION_SUBJECT = "parent_source_invocation_subject"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentSourcePlanSlot:
    """One source-owned selection row frozen before any process outcome."""

    source_work_id: str
    order_index: int
    source_parent_id: str
    effective_date: str
    edge_kind: str
    source_formula_request: "FinlandSourceFormulaOccurrenceRequest | None"

    def __post_init__(self) -> None:
        if type(self.source_work_id) is not str or not self.source_work_id:
            raise ValueError("parent plan slot requires an exact source work id")
        if type(self.order_index) is not int or self.order_index < 0:
            raise ValueError("parent plan slot order index must be non-negative")
        if type(self.source_parent_id) is not str or not self.source_parent_id:
            raise ValueError("parent plan slot requires its selected parent id")
        if type(self.effective_date) is not str:
            raise TypeError("parent plan slot effective date must be exact text")
        if type(self.edge_kind) is not str or not self.edge_kind:
            raise ValueError("parent plan slot requires its retained edge kind")
        if self.source_formula_request is not None:
            from lawvm.finland.source_formula_carriage import (
                FinlandSourceFormulaOccurrenceRequest,
                validate_finland_source_formula_occurrence_request,
            )

            if type(self.source_formula_request) is not FinlandSourceFormulaOccurrenceRequest:
                raise TypeError("parent plan slot has an unsupported source request")
            validate_finland_source_formula_occurrence_request(
                self.source_formula_request
            )
            if not self.source_formula_request.matches_route(
                amendment_id=self.source_work_id,
                parent_id=self.source_parent_id,
            ):
                raise ValueError("parent plan slot request names a foreign source")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentSourcePopulation:
    """Original selected parent population, captured before source outcomes."""

    parent_id: str
    replay_mode: str
    cutoff_date: str
    # Checked commencement of the base value the plan projects from, or "" when
    # the plan has no source-owned genesis date.
    base_date: str
    synthesize_repeal_placeholders: bool
    replace_same_numbered_section_insert: bool
    replace_same_numbered_container_insert: bool
    normalize_replay_text: bool
    allows_context_dependent_anchor_resolution: bool
    source_slots: tuple[FinlandParentSourcePlanSlot, ...]
    selection_residuals: tuple[AmendmentSourcePathology, ...]
    initial_state: ImmutableIRStateSnapshot
    initial_revision: int
    # Filled from the replay-owned invocation sinks after the source loop.
    # Positions are those of the predeclared slots, independent of terminals.
    normalization_captures: tuple[FrontendNormalizationCapture | None, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def normalization_capture_for(
        self, slot: FinlandParentSourcePlanSlot,
    ) -> FrontendNormalizationCapture | None:
        index = slot.order_index
        if (
            type(self.normalization_captures) is not tuple
            or len(self.normalization_captures) != len(self.source_slots)
            or not 0 <= index < len(self.source_slots)
            or self.source_slots[index] is not slot
        ):
            return None
        return self.normalization_captures[index]

    def __post_init__(self) -> None:
        if type(self.parent_id) is not str or not self.parent_id:
            raise ValueError("parent source population requires its parent id")
        if type(self.replay_mode) is not str or not self.replay_mode:
            raise ValueError("parent source population requires the actual replay mode")
        if type(self.cutoff_date) is not str:
            raise TypeError("parent source population cutoff must be exact text")
        if type(self.base_date) is not str:
            raise TypeError("parent source population base date must be exact text")
        for field_name, value in (
            ("synthesize_repeal_placeholders", self.synthesize_repeal_placeholders),
            ("replace_same_numbered_section_insert", self.replace_same_numbered_section_insert),
            ("replace_same_numbered_container_insert", self.replace_same_numbered_container_insert),
            ("normalize_replay_text", self.normalize_replay_text),
            ("allows_context_dependent_anchor_resolution", self.allows_context_dependent_anchor_resolution),
        ):
            if type(value) is not bool:
                raise TypeError(f"parent source population {field_name} must be exact bool")
        if type(self.source_slots) is not tuple or not all(
            type(slot) is FinlandParentSourcePlanSlot for slot in self.source_slots
        ):
            raise TypeError("parent source population must retain exact ordered slots")
        if tuple(slot.order_index for slot in self.source_slots) != tuple(
            range(len(self.source_slots))
        ):
            raise ValueError("parent source population order must be contiguous")
        if type(self.selection_residuals) is not tuple or not all(
            type(residual) is AmendmentSourcePathology
            for residual in self.selection_residuals
        ):
            raise TypeError("parent source population must retain selection residuals")
        if type(self.initial_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent source population requires the complete initial body")
        if type(self.initial_revision) is not int or self.initial_revision < 0:
            raise ValueError("parent source population revision must be non-negative")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentSourceInvocationSubject:
    """Actual process-call operands, read from the request immediately before the call.

    The parent loop captures the request's own work ids, replay mode, frozen
    slot and selected handoff before ``process_muutoslaki`` runs, beside the
    pre-call state snapshot. It records which subject the producer invoked;
    it is not an execution credential and does not select a receiving arm.
    """

    source_slot: FinlandParentSourcePlanSlot
    amendment_id: str
    parent_id: str
    replay_mode: str
    compiler_source_handoff: (
        "FinlandSelectedFamilyProcessHandoffBundle | StagedCompilerSourceAdmission | None"
    )
    input_state: ImmutableIRStateSnapshot
    input_revision: int

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.finland.compiler_source_selection.admit_staged_input import (
            StagedCompilerSourceAdmission,
        )
        from lawvm.finland.source_compilation_plan.handoff_bundle import (
            FinlandSelectedFamilyProcessHandoffBundle,
        )

        if type(self.source_slot) is not FinlandParentSourcePlanSlot:
            raise TypeError("invocation subject requires the exact frozen source slot")
        for field_name, value in (
            ("amendment_id", self.amendment_id),
            ("parent_id", self.parent_id),
            ("replay_mode", self.replay_mode),
        ):
            if type(value) is not str or not value:
                raise ValueError(f"invocation subject {field_name} must be exact text")
        if self.compiler_source_handoff is not None and type(
            self.compiler_source_handoff
        ) not in (FinlandSelectedFamilyProcessHandoffBundle, StagedCompilerSourceAdmission):
            raise TypeError("invocation subject handoff must be an exact handoff carrier")
        if type(self.input_state) is not ImmutableIRStateSnapshot:
            raise TypeError("invocation subject requires the pre-call state snapshot")
        if type(self.input_revision) is not int or self.input_revision < 0:
            raise ValueError("invocation subject revision must be non-negative")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentSourceProcessTerminal:
    """Actual process return and local receipts joined to one selected slot."""

    source_work_id: str
    order_index: int
    terminal_kind: FinlandParentSourceTerminalKind
    source_formula_request_present: bool
    input_state: ImmutableIRStateSnapshot
    input_revision: int
    returned_state: ImmutableIRStateSnapshot | None
    returned_revision: int | None
    process_evidence: "FinlandCompositionProcessEvidence | None"
    expected_source_wave: TimelineHistoryCompositionExpectedWave | None
    checked_wave_evidence: "FinlandCheckedTransitionHistoryProcessEvidence | None"
    source_formula_occurrence_result: "FinlandSourceFormulaOccurrenceResult | None"
    operations: tuple[LegalOperation, ...]
    mutation_events: tuple[ApplyMutationEvent, ...]
    write_audits: tuple["ObservedWriteAudit", ...]
    write_receipts: tuple[WriteReceipt, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    source_formula_occurrence_results: tuple[
        "FinlandSourceFormulaOccurrenceResult", ...
    ] = ()
    unresolved_detail: str = ""

    parser_operation_partition_results: tuple["FinlandSourcePartitionResult", ...] = ()
    source_formula_construction_accounts: tuple[FinlandSourceFormulaOccurrenceAccount, ...] = ()
    # Internal original FI process return body; not a second author-carried
    # crosswalk. Exception/unavailable terminals leave this None.
    original_process_result: "FinlandProcessPhaseResult | None" = None
    source_compilation_history_account: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None
    # Actual call operands; None only for a slot that never entered the process.
    invocation_subject: FinlandParentSourceInvocationSubject | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.core.observed_write_audit import ObservedWriteAudit
        from lawvm.finland.process_result_builder import (
            FinlandCheckedTransitionHistoryProcessEvidence,
            FinlandCompositionProcessEvidence,
            FinlandProcessPhaseResult,
        )
        from lawvm.finland.source_formula_carriage import (
            FinlandSourceFormulaOccurrenceResult,
        )
        from lawvm.finland.amendment_source_unit.selected_unit_partition import (
            SOURCE_PARTITION_RESULT_TYPES,
        )

        if type(self.source_work_id) is not str or not self.source_work_id:
            raise ValueError("parent process terminal requires its source work id")
        if type(self.order_index) is not int or self.order_index < 0:
            raise ValueError("parent process terminal order must be non-negative")
        if type(self.terminal_kind) is not FinlandParentSourceTerminalKind:
            raise TypeError("parent process terminal has an unsupported disposition")
        if type(self.source_formula_request_present) is not bool:
            raise TypeError("parent process source request marker must be exact bool")
        if type(self.input_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent process terminal requires its full input body")
        if type(self.input_revision) is not int or self.input_revision < 0:
            raise ValueError("parent process input revision must be non-negative")
        if (self.returned_state is None) != (self.returned_revision is None):
            raise ValueError("parent process return body and revision must be retained together")
        if self.returned_state is not None and type(self.returned_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent process return body must be an exact snapshot")
        if self.returned_revision is not None and (
            type(self.returned_revision) is not int or self.returned_revision < 0
        ):
            raise ValueError("parent process returned revision must be non-negative")
        if self.process_evidence is not None and type(self.process_evidence) is not FinlandCompositionProcessEvidence:
            raise TypeError("parent process terminal has foreign process evidence")
        if self.expected_source_wave is not None and type(
            self.expected_source_wave
        ) is not TimelineHistoryCompositionExpectedWave:
            raise TypeError("parent process terminal has a foreign wave expectation")
        if self.checked_wave_evidence is not None and type(
            self.checked_wave_evidence
        ) is not FinlandCheckedTransitionHistoryProcessEvidence:
            raise TypeError("parent process terminal has foreign checked evidence")
        if self.source_formula_occurrence_result is not None and type(
            self.source_formula_occurrence_result
        ) is not FinlandSourceFormulaOccurrenceResult:
            raise TypeError("parent process terminal has foreign source formula evidence")
        if type(self.source_formula_occurrence_results) is not tuple or any(
            type(result) is not FinlandSourceFormulaOccurrenceResult
            for result in self.source_formula_occurrence_results
        ):
            raise TypeError("parent process terminal has inexact source formula result rows")
        if type(self.parser_operation_partition_results) is not tuple or any(
            type(result) not in SOURCE_PARTITION_RESULT_TYPES
            for result in self.parser_operation_partition_results
        ):
            raise TypeError("parent process terminal has inexact parser partition result rows")
        if self.invocation_subject is not None and type(
            self.invocation_subject
        ) is not FinlandParentSourceInvocationSubject:
            raise TypeError("parent process terminal invocation subject must be exact")
        if type(self.source_formula_construction_accounts) is not tuple or any(
            type(account) is not FinlandSourceFormulaOccurrenceAccount
            for account in self.source_formula_construction_accounts
        ):
            raise TypeError("parent process terminal has inexact source construction accounts")
        if self.original_process_result is not None and type(
            self.original_process_result
        ) is not FinlandProcessPhaseResult:
            raise TypeError(
                "parent process terminal original_process_result must be the exact FI body"
            )
        if self.source_compilation_history_account is not None and type(
            self.source_compilation_history_account
        ) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError(
                "parent process terminal source_compilation_history_account must be exact"
            )
        if (
            self.source_compilation_history_account is not None
            and self.source_compilation_history_account.source_compilation_provenance
            is None
        ):
            raise ValueError(
                "parent process source_compilation_history_account requires provenance"
            )
        if self.original_process_result is not None:
            original_rows = self.original_process_result.parser_operation_partition_results
            if (
                len(self.parser_operation_partition_results) != len(original_rows)
                or any(
                    retained is not original
                    for retained, original in zip(
                        self.parser_operation_partition_results,
                        original_rows,
                        strict=True,
                    )
                )
            ):
                raise ValueError(
                    "parent process terminal partition rows must be the original returned body"
                )
            original_source_compilation = (
                self.original_process_result.source_compilation_history_accounts
            )
            if self.source_compilation_history_account is None:
                if original_source_compilation:
                    raise ValueError(
                        "parent process terminal omitted original source-compilation account"
                    )
            elif (
                len(original_source_compilation) != 1
                or self.source_compilation_history_account
                is not original_source_compilation[0]
            ):
                raise ValueError(
                    "parent process terminal source-compilation account must be "
                    "the original returned body"
                )
        if len(self.source_formula_occurrence_results) == 1:
            if self.source_formula_occurrence_result is not self.source_formula_occurrence_results[0]:
                raise ValueError(
                    "parent process singleton formula result lost its exact row"
                )
        elif self.source_formula_occurrence_result is not None:
            raise ValueError(
                "parent process singular formula result disagrees with its complete rows"
            )
        if (self.expected_source_wave is None) != (self.checked_wave_evidence is None):
            raise ValueError("parent process wave expectation and checked return must join")
        for field_name, rows, member_type in (
            ("operations", self.operations, LegalOperation),
            ("mutation_events", self.mutation_events, ApplyMutationEvent),
            ("write_audits", self.write_audits, ObservedWriteAudit),
            ("write_receipts", self.write_receipts, WriteReceipt),
            ("temporal_events", self.temporal_events, TemporalEvent),
            ("migration_events", self.migration_events, MigrationEvent),
        ):
            if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
                raise TypeError(f"parent process terminal.{field_name} is not exact")
        if type(self.unresolved_detail) is not str or len(self.unresolved_detail) > 400:
            raise ValueError("parent process unresolved detail must be bounded text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentFinalizationObservation:
    """One actual parent finalizer call, returned body, installation and raw return."""

    before_state: ImmutableIRStateSnapshot
    before_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int
    installed_state: ImmutableIRStateSnapshot
    installed_revision: int
    raw_parent_return: ImmutableIRStateSnapshot
    raw_parent_return_revision: int
    replay_mode: str
    normalize_replay_text: bool
    invocation_count: int
    operations_before: tuple[LegalOperation, ...]
    operations_after: tuple[LegalOperation, ...]
    temporal_events_before: tuple[TemporalEvent, ...]
    temporal_events_after: tuple[TemporalEvent, ...]
    migration_events_before: tuple[MigrationEvent, ...]
    migration_events_after: tuple[MigrationEvent, ...]
    write_receipts_before: tuple[WriteReceipt, ...]
    write_receipts_after: tuple[WriteReceipt, ...]
    mutation_events_before: tuple[ApplyMutationEvent, ...]
    mutation_events_after: tuple[ApplyMutationEvent, ...]
    write_audits_before: tuple["ObservedWriteAudit", ...]
    write_audits_after: tuple["ObservedWriteAudit", ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.core.observed_write_audit import ObservedWriteAudit

        for field_name, snapshot in (
            ("before_state", self.before_state),
            ("returned_state", self.returned_state),
            ("installed_state", self.installed_state),
            ("raw_parent_return", self.raw_parent_return),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(f"parent finalization {field_name} must be a full snapshot")
        for field_name, revision in (
            ("before_revision", self.before_revision),
            ("returned_revision", self.returned_revision),
            ("installed_revision", self.installed_revision),
            ("raw_parent_return_revision", self.raw_parent_return_revision),
        ):
            if type(revision) is not int or revision < 0:
                raise ValueError(f"parent finalization {field_name} must be non-negative")
        if type(self.replay_mode) is not str or not self.replay_mode:
            raise ValueError("parent finalization must retain the actual replay mode")
        if type(self.normalize_replay_text) is not bool:
            raise TypeError("parent finalization normalization input must be exact bool")
        if type(self.invocation_count) is not int or self.invocation_count != 1:
            raise ValueError("parent finalization custody requires exactly one actual call")
        for field_name, rows, member_type in (
            ("operations_before", self.operations_before, LegalOperation),
            ("operations_after", self.operations_after, LegalOperation),
            ("temporal_events_before", self.temporal_events_before, TemporalEvent),
            ("temporal_events_after", self.temporal_events_after, TemporalEvent),
            ("migration_events_before", self.migration_events_before, MigrationEvent),
            ("migration_events_after", self.migration_events_after, MigrationEvent),
            ("write_receipts_before", self.write_receipts_before, WriteReceipt),
            ("write_receipts_after", self.write_receipts_after, WriteReceipt),
            ("mutation_events_before", self.mutation_events_before, ApplyMutationEvent),
            ("mutation_events_after", self.mutation_events_after, ApplyMutationEvent),
            ("write_audits_before", self.write_audits_before, ObservedWriteAudit),
            ("write_audits_after", self.write_audits_after, ObservedWriteAudit),
        ):
            if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
                raise TypeError(f"parent finalization {field_name} is not exact")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentCompositionReceivingCandidate:
    """Candidate built only from frozen plan and actual parent returns."""

    base: IRStatute
    source_terminals: tuple[FinlandParentSourceProcessTerminal, ...]
    pre_process_state: ImmutableIRStateSnapshot
    pre_process_revision: int
    finalization: FinlandParentFinalizationObservation

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.base) is not IRStatute:
            raise TypeError("parent receiving candidate requires the full actual base")
        if type(self.source_terminals) is not tuple or not all(
            type(terminal) is FinlandParentSourceProcessTerminal
            for terminal in self.source_terminals
        ):
            raise TypeError("parent receiving candidate requires exact process terminals")
        if type(self.pre_process_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent receiving candidate requires its pre-process body")
        if type(self.pre_process_revision) is not int or self.pre_process_revision < 0:
            raise ValueError("parent receiving candidate revision must be non-negative")
        if type(self.finalization) is not FinlandParentFinalizationObservation:
            raise TypeError("parent receiving candidate requires actual finalization custody")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentReceivingFinding:
    code: FinlandParentReceivingFindingCode
    path: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not FinlandParentReceivingFindingCode:
            raise TypeError("parent receiving finding requires its exact code")
        if type(self.path) is not str or not self.path:
            raise ValueError("parent receiving finding requires its path")
        if type(self.detail) is not str or len(self.detail) > 400:
            raise ValueError("parent receiving finding detail must be bounded text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentCompositionReceivingDisagreement:
    """FI refusal preserving both pre-outcome subject and returned candidate."""

    expected_population: FinlandParentSourcePopulation
    candidate: FinlandParentCompositionReceivingCandidate
    findings: tuple[FinlandParentReceivingFinding, ...]
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("parent receiving refusal requires original source population")
        if type(self.candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("parent receiving refusal requires its submitted candidate")
        if type(self.findings) is not tuple or not self.findings or not all(
            type(finding) is FinlandParentReceivingFinding for finding in self.findings
        ):
            raise TypeError("parent receiving refusal requires typed disagreements")
        if self.prepared_input_relation is not None and type(
            self.prepared_input_relation
        ) is not TimelineParentCompilerInputRelation:
            raise TypeError("parent refusal must retain exact prepared-input originals")


class FinlandParentCompositionRouteKind(Enum):
    """Closed FI whole-parent assembly route after exact receiving proof."""

    CHECKED = "checked"
    OUTSIDE = "outside"
    OUTSIDE_ORDINARY = "outside_ordinary"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentOutsideCompositionAgreement:
    """Complete nonempty all-Outside parent intake; non-membership only."""

    expected_population: FinlandParentSourcePopulation
    candidate: FinlandParentCompositionReceivingCandidate
    prepared_input_relation: TimelineParentCompilerInputRelation
    route_kind: ClassVar[FinlandParentCompositionRouteKind] = (
        FinlandParentCompositionRouteKind.OUTSIDE
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("Outside agreement requires the exact frozen population")
        if type(self.candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("Outside agreement requires the exact actual candidate")
        if type(self.prepared_input_relation) is not TimelineParentCompilerInputRelation:
            raise TypeError("Outside agreement requires exact prepared-input custody")
        if not self.expected_population.source_slots:
            raise ValueError("Outside agreement requires a nonempty frozen source plan")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentOutsideCompositionDisagreement:
    """FI Outside-arm refusal retaining frozen plan and returned candidate."""

    expected_population: FinlandParentSourcePopulation
    candidate: FinlandParentCompositionReceivingCandidate
    findings: tuple[FinlandParentReceivingFinding, ...]
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None
    route_kind: ClassVar[FinlandParentCompositionRouteKind] = (
        FinlandParentCompositionRouteKind.OUTSIDE
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("Outside refusal requires original source population")
        if type(self.candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("Outside refusal requires its submitted candidate")
        if type(self.findings) is not tuple or not self.findings or not all(
            type(finding) is FinlandParentReceivingFinding for finding in self.findings
        ):
            raise TypeError("Outside refusal requires typed disagreements")
        if self.prepared_input_relation is not None and type(
            self.prepared_input_relation
        ) is not TimelineParentCompilerInputRelation:
            raise TypeError("Outside refusal must retain exact prepared-input originals")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentOutsideOrdinaryCompositionAgreement:
    """Multi-source outside-ordinary parent intake with retained history accounts."""

    expected_population: FinlandParentSourcePopulation
    candidate: FinlandParentCompositionReceivingCandidate
    prepared_input_relation: TimelineParentCompilerInputRelation
    route_kind: ClassVar[FinlandParentCompositionRouteKind] = (
        FinlandParentCompositionRouteKind.OUTSIDE_ORDINARY
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not FinlandParentSourcePopulation:
            raise TypeError(
                "Outside-ordinary agreement requires the exact frozen population"
            )
        if type(self.candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("Outside-ordinary agreement requires the exact actual candidate")
        if type(self.prepared_input_relation) is not TimelineParentCompilerInputRelation:
            raise TypeError("Outside-ordinary agreement requires exact prepared-input custody")
        if len(self.expected_population.source_slots) < 2:
            raise ValueError(
                "Outside-ordinary agreement requires at least two frozen source slots"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParentOutsideOrdinaryCompositionDisagreement:
    """FI Outside-ordinary refusal retaining frozen plan and returned candidate."""

    expected_population: FinlandParentSourcePopulation
    candidate: FinlandParentCompositionReceivingCandidate
    findings: tuple[FinlandParentReceivingFinding, ...]
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None
    route_kind: ClassVar[FinlandParentCompositionRouteKind] = (
        FinlandParentCompositionRouteKind.OUTSIDE_ORDINARY
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("Outside-ordinary refusal requires original source population")
        if type(self.candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("Outside-ordinary refusal requires its submitted candidate")
        if type(self.findings) is not tuple or not self.findings or not all(
            type(finding) is FinlandParentReceivingFinding for finding in self.findings
        ):
            raise TypeError("Outside-ordinary refusal requires typed disagreements")
        if self.prepared_input_relation is not None and type(
            self.prepared_input_relation
        ) is not TimelineParentCompilerInputRelation:
            raise TypeError("Outside-ordinary refusal must retain exact prepared-input originals")


__all__ = [
    "FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID",
    "FinlandCheckedTransitionHistoryIngressInput",
    "FinlandCheckedTransitionOutcomeBodies",
    "HistoryIngressProcessCheckpointExpectation",
    "FinlandParentSourceTerminalKind",
    "FinlandParentReceivingFindingCode",
    "FinlandParentSourcePlanSlot",
    "FinlandParentSourcePopulation",
    "FinlandParentSourceProcessTerminal",
    "FinlandParentFinalizationObservation",
    "FinlandParentCompositionReceivingCandidate",
    "FinlandParentReceivingFinding",
    "FinlandParentCompositionReceivingDisagreement",
    "FinlandParentCompositionRouteKind",
    "FinlandParentOutsideCompositionAgreement",
    "FinlandParentOutsideCompositionDisagreement",
    "FinlandParentOutsideOrdinaryCompositionAgreement",
    "FinlandParentOutsideOrdinaryCompositionDisagreement",
    "FinlandSourceCompilationNegativeUnitSpec",
    "FinlandSourceCompilationHistoryAccountPair",
    "adapt_finland_checked_transitions_to_history_input",
    "adapt_finland_source_compilation_eligibility_negatives_to_history_input",
    "adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input",
    "parser_operation_partition_disagreement_upstream_root",
    "rebuild_finland_source_compilation_eligibility_negatives_history_input",
    "rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input",
    "rebuild_finland_source_compilation_history_input",
    "produced_plan_requires_transition_bodies",
]
