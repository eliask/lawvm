"""Consume checked plan-bound Replace computations into six dispositions.

This Finland-local boundary prepares non-executing history-ingress inputs.  It
does not install history, mint authority, or reinterpret source material.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import resolve_required
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandCheckedActualEnactedFixedDatePlan,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceIdempotenceAccount,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandPlannedExactSectionReplaceSubject,
)
from lawvm.finland.exact_node_replace_seal_adapter import (
    attrs_inclusive_payload_value_root,
)
from lawvm.finland.phase_local_admission import FinlandReplaceAttemptPopulation
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionComputation,
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionLiveWitnessPopulation,
    RequiredReplaceEffectUnresolved,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionContradicted,
    TransitionRejected,
    TransitionUnavailable,
    TransitionWithheld,
)
from lawvm.finland.structural_replace_transition_check import (
    FinlandCheckedStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceTransitionAgreement,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.ops import ResolvedOp

_DISPOSITION_DOMAIN = "fi.structural_replace_history_ingress_disposition.v1"
_ACCOUNT_DOMAIN = "fi.structural_replace_transition_consumer_account.v2"
_BLOCKED_DOMAIN = "fi.structural_replace_transition_consumer_blocked.v1"

FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID = (
    "fi.structural_replace_transition_consumer.checked_plan_order.v2"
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


def _path_json(
    path: tuple[tuple[str, str], ...] | None,
) -> list[list[str]] | None:
    return None if path is None else [list(step) for step in path]


@dataclass(frozen=True, slots=True)
class _ReplaceDisposition:
    """Common exact references retained by every closed disposition species."""

    subject: FinlandPlannedExactSectionReplaceSubject
    transition_instant: str
    computation_root: str
    transition_check_root: str
    outcome_root: str
    attempt_root: str
    before_state_root: str
    after_state_root: str
    unresolved: RequiredReplaceEffectUnresolved | None
    disposition_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandPlannedExactSectionReplaceSubject:
            raise TypeError("disposition subject must be exactly typed")
        if self.transition_instant != self.subject.transition_instant:
            raise ValueError("disposition instant does not join subject")
        for name, value in (
            ("computation_root", self.computation_root),
            ("transition_check_root", self.transition_check_root),
            ("outcome_root", self.outcome_root),
            ("attempt_root", self.attempt_root),
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
        ):
            _require_hash(value, name)
        positive = type(self) in {ReplaceSuccessorInput, ReplaceBenignHeadPreserved}
        if positive != (self.unresolved is None):
            raise ValueError(
                "positive dispositions omit unresolved influence; negatives retain it"
            )
        extra: dict[str, JsonValue] = {}
        if type(self) is ReplaceSuccessorInput:
            extra = {
                "resolved_target_path": _path_json(self.resolved_target_path),
                "landed_section_root": self.landed_section.snapshot_root,
                "checked_postcondition_root": self.checked_postcondition_root,
            }
        elif type(self) is ReplaceBenignHeadPreserved:
            extra = {
                "idempotence_account_root": self.idempotence_account.account_root,
            }
        object.__setattr__(
            self,
            "disposition_root",
            leaf_hash(
                _DISPOSITION_DOMAIN,
                {
                    "species": type(self).__name__,
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.transition_instant,
                    "computation_root": self.computation_root,
                    "transition_check_root": self.transition_check_root,
                    "outcome_root": self.outcome_root,
                    "attempt_root": self.attempt_root,
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "unresolved_root": (
                        None
                        if self.unresolved is None
                        else self.unresolved.unresolved_root
                    ),
                    **extra,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class ReplaceSuccessorInput(_ReplaceDisposition):
    """One checked changed-state successor input with dereferenceable content."""

    resolved_target_path: tuple[tuple[str, str], ...]
    landed_section: ImmutableIRStateSnapshot
    checked_postcondition_root: str

    def __post_init__(self) -> None:
        if type(self.resolved_target_path) is not tuple or not self.resolved_target_path:
            raise ValueError("successor input requires a resolved target path")
        if self.resolved_target_path != self.subject.target.address.path:
            raise ValueError(
                "successor input canonical address does not equal declared target"
            )
        if type(self.landed_section) is not ImmutableIRStateSnapshot:
            raise TypeError("successor input landed section must be immutable")
        if self.landed_section.snapshot_root != self.landed_section.recompute_root():
            raise ValueError("successor input landed section root is stale")
        landed = self.landed_section.to_ir_node()
        if landed.kind is not IRNodeKind.SECTION:
            raise ValueError("successor input landed content must be one section")
        _require_hash(self.checked_postcondition_root, "checked_postcondition_root")
        if self.checked_postcondition_root != self.after_state_root:
            raise ValueError("successor postcondition does not join transition")
        super(ReplaceSuccessorInput, self).__post_init__()


@dataclass(frozen=True, slots=True)
class ReplaceBenignHeadPreserved(_ReplaceDisposition):
    """One fully proved benign Replace with no successor candidate."""

    idempotence_account: FinlandExactReplaceIdempotenceAccount

    def __post_init__(self) -> None:
        if type(self.idempotence_account) is not FinlandExactReplaceIdempotenceAccount:
            raise TypeError("benign disposition requires exact idempotence account")
        if self.before_state_root != self.after_state_root:
            raise ValueError("benign disposition must preserve the local head")
        super(ReplaceBenignHeadPreserved, self).__post_init__()


@dataclass(frozen=True, slots=True)
class ReplaceRejectedAttempt(_ReplaceDisposition):
    pass


@dataclass(frozen=True, slots=True)
class ReplaceWithheldAttempt(_ReplaceDisposition):
    pass


@dataclass(frozen=True, slots=True)
class ReplaceUnavailableAttempt(_ReplaceDisposition):
    pass


@dataclass(frozen=True, slots=True)
class ReplaceContradictedAttempt(_ReplaceDisposition):
    pass


FinlandStructuralReplaceDisposition = (
    ReplaceSuccessorInput
    | ReplaceBenignHeadPreserved
    | ReplaceRejectedAttempt
    | ReplaceWithheldAttempt
    | ReplaceUnavailableAttempt
    | ReplaceContradictedAttempt
)


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceConsumerAccount:
    """Complete installable positive disposition population."""

    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation
    attempt_population: FinlandReplaceAttemptPopulation
    plan_value_root: str
    plan_account_root: str
    checked_handoff_account_root: str
    affected_work_id: str
    dispositions: tuple[
        ReplaceSuccessorInput | ReplaceBenignHeadPreserved, ...
    ]
    expected_before_state_root: str
    folded_state: ImmutableIRStateSnapshot
    covered_target_paths: tuple[tuple[tuple[str, str], ...], ...]
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    @property
    def checked_transition_root(self) -> str:
        return self.checked_population.checked_root

    def __post_init__(self) -> None:
        if (
            type(self.checked_population)
            is not FinlandCheckedStructuralReplaceTransitionPopulation
        ):
            raise TypeError("consumer checked population must be exactly typed")
        if type(self.attempt_population) is not FinlandReplaceAttemptPopulation:
            raise TypeError("consumer attempt population must be exactly typed")
        if (
            self.attempt_population.population_root
            != self.checked_population.population.attempt_population_root
        ):
            raise ValueError("consumer attempt population does not join checked body")
        for name, value in (
            ("checked_transition_root", self.checked_transition_root),
            ("plan_value_root", self.plan_value_root),
            ("plan_account_root", self.plan_account_root),
            ("checked_handoff_account_root", self.checked_handoff_account_root),
            ("expected_before_state_root", self.expected_before_state_root),
        ):
            _require_hash(value, name)
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("consumer affected work must be non-empty text")
        if type(self.dispositions) is not tuple or not self.dispositions:
            raise ValueError("consumer account requires positive dispositions")
        if any(
            type(item) not in {ReplaceSuccessorInput, ReplaceBenignHeadPreserved}
            for item in self.dispositions
        ):
            raise TypeError("installable account may contain only positive dispositions")
        if type(self.folded_state) is not ImmutableIRStateSnapshot:
            raise TypeError("consumer folded state must be immutable")
        if self.folded_state.snapshot_root != self.folded_state.recompute_root():
            raise ValueError("consumer folded state root is stale")
        expected_after = self.expected_before_state_root
        for disposition in self.dispositions:
            if disposition.before_state_root != expected_after:
                raise ValueError("positive disposition sequence is discontinuous")
            expected_after = disposition.after_state_root
        if self.folded_state.snapshot_root != expected_after:
            raise ValueError("folded state does not join positive dispositions")
        applied_paths = tuple(
            item.resolved_target_path
            for item in self.dispositions
            if type(item) is ReplaceSuccessorInput
        )
        if self.covered_target_paths != applied_paths:
            raise ValueError("covered paths must equal changed successor targets")
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _ACCOUNT_DOMAIN,
                {
                    "checked_transition_root": self.checked_transition_root,
                    "plan_value_root": self.plan_value_root,
                    "plan_account_root": self.plan_account_root,
                    "checked_handoff_account_root": self.checked_handoff_account_root,
                    "affected_work_id": self.affected_work_id,
                    "disposition_roots": [
                        item.disposition_root for item in self.dispositions
                    ],
                    "expected_before_state_root": self.expected_before_state_root,
                    "folded_state_root": self.folded_state.snapshot_root,
                    "covered_target_paths": [
                        _path_json(path) for path in self.covered_target_paths
                    ],
                    "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceConsumerBlocked:
    """Complete disposition account that makes no installation claim."""

    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation
    attempt_population: FinlandReplaceAttemptPopulation
    plan_value_root: str
    plan_account_root: str
    checked_handoff_account_root: str
    affected_work_id: str
    dispositions: tuple[FinlandStructuralReplaceDisposition, ...]
    expected_before_state_root: str
    unresolved_effects: tuple[RequiredReplaceEffectUnresolved, ...]
    blocked_root: str = field(init=False)

    diagnostic_code: ClassVar[str] = "FI_STRUCTURAL_REPLACE_CONSUMER_BLOCKED"
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    @property
    def checked_transition_root(self) -> str:
        return self.checked_population.checked_root

    def __post_init__(self) -> None:
        if (
            type(self.checked_population)
            is not FinlandCheckedStructuralReplaceTransitionPopulation
        ):
            raise TypeError("blocked checked population must be exactly typed")
        if type(self.attempt_population) is not FinlandReplaceAttemptPopulation:
            raise TypeError("blocked attempt population must be exactly typed")
        if (
            self.attempt_population.population_root
            != self.checked_population.population.attempt_population_root
        ):
            raise ValueError("blocked attempt population does not join checked body")
        for name, value in (
            ("checked_transition_root", self.checked_transition_root),
            ("plan_value_root", self.plan_value_root),
            ("plan_account_root", self.plan_account_root),
            ("checked_handoff_account_root", self.checked_handoff_account_root),
            ("expected_before_state_root", self.expected_before_state_root),
        ):
            _require_hash(value, name)
        if type(self.dispositions) is not tuple or not self.dispositions:
            raise ValueError("blocked consumer requires complete dispositions")
        negatives = tuple(
            item.unresolved
            for item in self.dispositions
            if item.unresolved is not None
        )
        if not negatives or negatives != self.unresolved_effects:
            raise ValueError("blocked consumer must retain every unresolved effect")
        object.__setattr__(
            self,
            "blocked_root",
            leaf_hash(
                _BLOCKED_DOMAIN,
                {
                    "checked_transition_root": self.checked_transition_root,
                    "plan_value_root": self.plan_value_root,
                    "plan_account_root": self.plan_account_root,
                    "checked_handoff_account_root": self.checked_handoff_account_root,
                    "affected_work_id": self.affected_work_id,
                    "disposition_roots": [
                        item.disposition_root for item in self.dispositions
                    ],
                    "expected_before_state_root": self.expected_before_state_root,
                    "unresolved_roots": [
                        item.unresolved_root for item in self.unresolved_effects
                    ],
                    "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
                },
            ),
        )


FinlandStructuralReplaceConsumerResult = (
    FinlandStructuralReplaceConsumerAccount
    | FinlandStructuralReplaceConsumerBlocked
)


def _build_disposition(
    *,
    computation: FinlandStructuralReplaceTransitionComputation,
    agreement: FinlandStructuralReplaceTransitionAgreement,
) -> FinlandStructuralReplaceDisposition:
    result = computation.result
    outcome = result.outcome
    if type(result) is TransitionApplied:
        witness = computation.live_witness
        if witness is None:
            raise ValueError("applied computation lacks checked live witness")
        declared_target = tuple(computation.subject.target.address.path)
        selected = computation.attempt.binding.selected_candidate
        if (
            selected is None
            or selected.resolved_path != declared_target
            or selected.declared_target_path != declared_target
            or witness.canonical_legal_path != declared_target
            or outcome.declared_target_path != declared_target
            or outcome.resolved_target_path != declared_target
        ):
            raise ValueError(
                "successor candidate canonical address does not equal declared target"
            )
        landed = resolve_required(
            witness.after_snapshot.to_ir_node(),
            witness.native_mutation_path,
        )
        landed_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=landed)
        if (
            attrs_inclusive_payload_value_root(landed_snapshot.to_ir_node())
            != computation.subject.payload_value_root
        ):
            raise ValueError("landed section does not equal planned payload")
        return ReplaceSuccessorInput(
            subject=computation.subject,
            transition_instant=computation.subject.transition_instant,
            computation_root=computation.computation_root,
            transition_check_root=agreement.check_root,
            outcome_root=outcome.outcome_root,
            attempt_root=computation.attempt.attempt_root,
            before_state_root=outcome.before_state_root,
            after_state_root=outcome.after_state_root,
            unresolved=None,
            resolved_target_path=witness.canonical_legal_path,
            landed_section=landed_snapshot,
            checked_postcondition_root=outcome.after_state_root,
        )
    if type(result) is TransitionBenignNoWrite:
        account = outcome.idempotence_account
        if account is None:
            raise ValueError("benign computation lacks idempotence account")
        return ReplaceBenignHeadPreserved(
            subject=computation.subject,
            transition_instant=computation.subject.transition_instant,
            computation_root=computation.computation_root,
            transition_check_root=agreement.check_root,
            outcome_root=outcome.outcome_root,
            attempt_root=computation.attempt.attempt_root,
            before_state_root=outcome.before_state_root,
            after_state_root=outcome.after_state_root,
            unresolved=None,
            idempotence_account=account,
        )
    unresolved = result.unresolved
    if unresolved is None:
        raise ValueError("negative computation lacks unresolved influence")
    if type(result) is TransitionRejected:
        disposition_type = ReplaceRejectedAttempt
    elif type(result) is TransitionWithheld:
        disposition_type = ReplaceWithheldAttempt
    elif type(result) is TransitionUnavailable:
        disposition_type = ReplaceUnavailableAttempt
    elif type(result) is TransitionContradicted:
        disposition_type = ReplaceContradictedAttempt
    else:
        raise TypeError("computation result is outside the closed transition union")
    return disposition_type(
        subject=computation.subject,
        transition_instant=computation.subject.transition_instant,
        computation_root=computation.computation_root,
        transition_check_root=agreement.check_root,
        outcome_root=outcome.outcome_root,
        attempt_root=computation.attempt.attempt_root,
        before_state_root=outcome.before_state_root,
        after_state_root=outcome.after_state_root,
        unresolved=unresolved,
    )


def consume_finland_structural_replace_transition_outcomes(
    *,
    checked_population: FinlandCheckedStructuralReplaceTransitionPopulation,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    attempt_population: FinlandReplaceAttemptPopulation,
    fold_state: IRNode | None,
    expected_before_state_root: str,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    live_witnesses: FinlandStructuralReplaceTransitionLiveWitnessPopulation,
    transition_context: FinlandStructuralReplaceTransitionContext,
) -> FinlandStructuralReplaceConsumerResult:
    """Consume every checked computation and return installable or blocked."""

    from lawvm.finland.actual_enacted_fixed_date_plan import Produced
    if type(checked_population) is not FinlandCheckedStructuralReplaceTransitionPopulation:
        raise TypeError("consumer requires checked transition population")
    if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
        raise TypeError("consumer checked plan must be exactly typed")
    if checked_plan != transition_context.checked_plan:
        raise ValueError("consumer checked plan does not join transition context")
    if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        raise TypeError("consumer checked handoff must be exactly typed")
    if type(attempt_population) is not FinlandReplaceAttemptPopulation:
        raise TypeError("consumer attempt population must be exactly typed")
    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError("consumer member population must be exactly typed")
    if type(live_witnesses) is not FinlandStructuralReplaceTransitionLiveWitnessPopulation:
        raise TypeError("consumer live witnesses must be exactly typed")
    population = checked_population.population
    if attempt_population.population_root != population.attempt_population_root:
        raise ValueError("consumer attempt population does not join checked transition")
    if member_effect_population.population_root != population.member_effect_population_root:
        raise ValueError("consumer member population does not join checked transition")
    expected_before_state_root = _require_hash(
        expected_before_state_root,
        "expected_before_state_root",
    )
    if expected_before_state_root != transition_context.before_state_root:
        raise ValueError("consumer prestate does not join transition context")
    product = checked_plan.product
    if type(product) is not Produced:
        raise ValueError("consumer requires Produced checked plan")
    if len(checked_population.agreements) != len(population.computations):
        raise ValueError("consumer check population is incomplete")
    dispositions = tuple(
        _build_disposition(computation=computation, agreement=agreement)
        for computation, agreement in zip(
            population.computations,
            checked_population.agreements,
            strict=True,
        )
    )
    unresolved = tuple(
        item.unresolved for item in dispositions if item.unresolved is not None
    )
    if unresolved:
        return FinlandStructuralReplaceConsumerBlocked(
            checked_population=checked_population,
            attempt_population=attempt_population,
            plan_value_root=product.plan.plan_value_root,
            plan_account_root=product.account.account_root,
            checked_handoff_account_root=checked_handoff.account.account_root,
            affected_work_id=population.affected_work_id,
            dispositions=dispositions,
            expected_before_state_root=expected_before_state_root,
            unresolved_effects=unresolved,
        )
    if fold_state is None:
        raise ValueError("positive consumer requires the actual private fold state")
    if type(fold_state) is not IRNode:
        raise TypeError("positive consumer fold state must be exactly IRNode")
    try:
        folded_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=fold_state)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        raise ValueError(f"consumer fold snapshot failed: {error}") from error
    positive_dispositions: list[
        ReplaceSuccessorInput | ReplaceBenignHeadPreserved
    ] = []
    for item in dispositions:
        if type(item) is ReplaceSuccessorInput:
            positive_dispositions.append(item)
        elif type(item) is ReplaceBenignHeadPreserved:
            positive_dispositions.append(item)
        else:
            raise RuntimeError("blocked dispositions reached installable account")
    checked_positive_dispositions = tuple(positive_dispositions)
    covered = tuple(
        item.resolved_target_path
        for item in checked_positive_dispositions
        if type(item) is ReplaceSuccessorInput
    )
    return FinlandStructuralReplaceConsumerAccount(
        checked_population=checked_population,
        attempt_population=attempt_population,
        plan_value_root=product.plan.plan_value_root,
        plan_account_root=product.account.account_root,
        checked_handoff_account_root=checked_handoff.account.account_root,
        affected_work_id=population.affected_work_id,
        dispositions=checked_positive_dispositions,
        expected_before_state_root=expected_before_state_root,
        folded_state=folded_snapshot,
        covered_target_paths=covered,
    )


def resolved_op_covered_by_structural_replace_consumer(
    rop: "ResolvedOp",
    account: FinlandStructuralReplaceConsumerAccount,
) -> bool:
    """Return whether a ResolvedOp target joins a changed successor target."""

    if type(account) is not FinlandStructuralReplaceConsumerAccount:
        raise TypeError("account must be exactly FinlandStructuralReplaceConsumerAccount")
    address = rop.resolved_target_address
    if address is None:
        return False
    path = address.path
    return type(path) is tuple and bool(path) and path in account.covered_target_paths


def reject_selected_family_resolved_op_reconstruction(
    resolved: list["ResolvedOp"],
    account: FinlandStructuralReplaceConsumerAccount,
) -> list["ResolvedOp"]:
    """Fail loud if selected-family ResolvedOp authority is reconstructed."""

    if type(account) is not FinlandStructuralReplaceConsumerAccount:
        raise TypeError("account must be exactly FinlandStructuralReplaceConsumerAccount")
    for resolved_op in resolved:
        if resolved_op_covered_by_structural_replace_consumer(resolved_op, account):
            raise ValueError(
                "FI_SELECTED_FAMILY_RESOLVEDOP_RECONSTRUCTION: selected-family "
                "ResolvedOp must not be reconstructed after checked consumption"
            )
    return resolved


__all__ = [
    "FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID",
    "FinlandStructuralReplaceConsumerAccount",
    "FinlandStructuralReplaceConsumerBlocked",
    "FinlandStructuralReplaceConsumerResult",
    "ReplaceBenignHeadPreserved",
    "ReplaceContradictedAttempt",
    "ReplaceRejectedAttempt",
    "ReplaceSuccessorInput",
    "ReplaceUnavailableAttempt",
    "ReplaceWithheldAttempt",
    "consume_finland_structural_replace_transition_outcomes",
    "reject_selected_family_resolved_op_reconstruction",
    "resolved_op_covered_by_structural_replace_consumer",
]
