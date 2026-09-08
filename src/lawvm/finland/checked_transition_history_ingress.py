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
from typing import ClassVar, final

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedTransitionSourceAccountRoots,
    TimelineCommittedVersionInput,
    TimelineEffectiveInstantActivation,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineInfluenceScope,
    TimelineProvedExclusionInput,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
)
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

FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID = (
    "lawvm.fi.checked_transition_history_ingress.whole_section_replace.v1"
)
_CHECKPOINT_DOMAIN = "fi.history_ingress_process_checkpoint_expectation.v1"
_K = TimelineHistoryInputSourceTerminalKind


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
    )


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


__all__ = [
    "FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID",
    "FinlandCheckedTransitionHistoryIngressInput",
    "FinlandCheckedTransitionOutcomeBodies",
    "HistoryIngressProcessCheckpointExpectation",
    "adapt_finland_checked_transitions_to_history_input",
    "produced_plan_requires_transition_bodies",
]
