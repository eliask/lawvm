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

from dataclasses import dataclass, field
from enum import Enum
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
    TimelineCommittedVersionInput,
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
)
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
from lawvm.substrate.roots import leaf_hash

_CHECK_DOMAIN = "fi.checked_transition_history_ingress_check.v1"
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
        ):
            if optional is not None:
                _require_hash(optional, name)
        for name, count in (
            ("committed_version_terminal_count", self.committed_version_terminal_count),
            ("influence_count", self.influence_count),
        ):
            if type(count) is not int or count < 0:
                raise ValueError(f"{name} must be a non-negative int")
        object.__setattr__(
            self,
            "check_root",
            leaf_hash(
                _CHECK_DOMAIN,
                {
                    "disposition": "agreement",
                    "history_input_account_root": self.history_input_account_root,
                    "checkpoint_expectation_root": self.checkpoint_expectation_root,
                    "checked_input_account_root": self.checked_input_account_root,
                    "checked_closure_root": self.checked_closure_root,
                    "checked_plan_account_root": self.checked_plan_account_root,
                    "checked_transition_root": self.checked_transition_root,
                    "checked_disposition_root": self.checked_disposition_root,
                    "committed_version_terminal_count": (
                        self.committed_version_terminal_count
                    ),
                    "influence_count": self.influence_count,
                },
            ),
        )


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
) -> FinlandCheckedTransitionHistoryIngressCheckResult:
    """Return the typed Finland agreement/disagreement for one exact frame."""

    try:
        _check_ingress_or_raise(ingress=ingress, account=account)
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
    )


__all__ = [
    "FinlandCheckedTransitionHistoryIngressAgreement",
    "FinlandCheckedTransitionHistoryIngressCheckResult",
    "FinlandCheckedTransitionHistoryIngressDisagreement",
    "FinlandCheckedTransitionHistoryIngressDisagreementCode",
    "check_finland_checked_transition_history_ingress",
]
