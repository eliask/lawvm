"""Finland direct source-order consumer of sealed Replace transition outcomes.

Walks sealed structural Replace outcomes in source order and binds them as the
typed owner of selected-family apply results for one maintained compile→apply
attempt.  Does not re-admit, does not re-run structural transition, and does
not mint history/PIT or portable permits.

Selected-family exact whole-section REPLACE no longer mints ``ResolvedOp`` on
the source-formula route; sealed outcomes are the sole semantic owner for that
family.  The host still exposes covered target paths so a post-fold leak guard
can fail loud if a selected-family ``ResolvedOp`` is reconstructed.
"""


from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionLiveWitnessPopulation,
    FinlandStructuralReplaceTransitionOutcome,
    FinlandStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceTransitionTerminal,
)
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.phase_local_admission import (
    FinlandReplaceAttemptPopulation,
)
from lawvm.finland.phase_local_admission_check import (
    check_finland_replace_attempt_population,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_live_witness,
)
from lawvm.finland.structural_replace_transition_check import (
    check_finland_structural_replace_outcome_against_attempt,
    check_finland_structural_replace_transition_sequence,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.ops import ResolvedOp

_BINDING_DOMAIN = "fi.structural_replace_transition_consumer_binding.v1"
_ACCOUNT_DOMAIN = "fi.structural_replace_transition_consumer_account.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID = (
    "fi.structural_replace_transition_consumer.source_order.v1"
)

_FOLDABLE_TERMINALS = frozenset(
    {
        FinlandStructuralReplaceTransitionTerminal.APPLIED,
        FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
    }
)

def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(path: tuple[tuple[str, str], ...] | None) -> list[list[str]] | None:
    if path is None:
        return None
    return [list(step) for step in path]


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceConsumerBinding:
    """One source-order binding from a sealed transition outcome into the fold."""

    attempt_order: int
    label: str
    outcome_root: str
    member_identity: str
    member_effect_root: str
    attempt_root: str
    admission_decision_root: str | None
    operation_identity: str
    transaction_identity: str
    declared_target_path: tuple[tuple[str, str], ...]
    resolved_target_path: tuple[tuple[str, str], ...] | None
    before_state_root: str
    after_state_root: str
    terminal: FinlandStructuralReplaceTransitionTerminal
    receipt_root: str | None
    audit_root: str | None
    boundary_root: str | None
    binding_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
        if type(self.label) is not str or not self.label:
            raise ValueError("binding label must be non-empty text")
        _require_hash(self.outcome_root, "outcome_root")
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.member_effect_root, "member_effect_root")
        _require_hash(self.attempt_root, "attempt_root")
        if self.admission_decision_root is not None:
            _require_hash(self.admission_decision_root, "admission_decision_root")
        _require_hash(self.operation_identity, "operation_identity")
        _require_hash(self.transaction_identity, "transaction_identity")
        if type(self.declared_target_path) is not tuple or not self.declared_target_path:
            raise ValueError("declared_target_path must be a non-empty path tuple")
        if self.resolved_target_path is not None and type(self.resolved_target_path) is not tuple:
            raise TypeError("resolved_target_path must be a path tuple when present")
        _require_hash(self.before_state_root, "before_state_root")
        _require_hash(self.after_state_root, "after_state_root")
        if self.receipt_root is not None:
            _require_hash(self.receipt_root, "receipt_root")
        if self.audit_root is not None:
            _require_hash(self.audit_root, "audit_root")
        if self.boundary_root is not None:
            _require_hash(self.boundary_root, "boundary_root")
        if type(self.terminal) is not FinlandStructuralReplaceTransitionTerminal:
            raise TypeError("binding terminal must be exactly typed")
        object.__setattr__(
            self,
            "binding_root",
            leaf_hash(
                _BINDING_DOMAIN,
                {
                    "attempt_order": self.attempt_order,
                    "label": self.label,
                    "outcome_root": self.outcome_root,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "attempt_root": self.attempt_root,
                    "admission_decision_root": self.admission_decision_root,
                    "operation_identity": self.operation_identity,
                    "transaction_identity": self.transaction_identity,
                    "declared_target_path": _path_json(self.declared_target_path),
                    "resolved_target_path": _path_json(self.resolved_target_path),
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "terminal": self.terminal.value,
                    "receipt_root": self.receipt_root,
                    "audit_root": self.audit_root,
                    "boundary_root": self.boundary_root,
                    "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceConsumerAccount:
    """Source-order consumer account over one sealed transition population."""

    transition_population_root: str
    member_effect_population_root: str
    attempt_population_root: str
    affected_work_id: str
    bindings: tuple[FinlandStructuralReplaceConsumerBinding, ...]
    expected_before_state_root: str
    transition_context_before_state_root: str
    transition_context_initial_state_revision: int
    folded_after_state_root: str
    folded_after_node_count: int | None
    covered_target_paths: tuple[tuple[tuple[str, str], ...], ...]
    coverage_total: int
    coverage_folded: int
    coverage_residual: int
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.transition_population_root, "transition_population_root")
        _require_hash(
            self.member_effect_population_root,
            "member_effect_population_root",
        )
        _require_hash(self.attempt_population_root, "attempt_population_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.bindings) is not tuple or not self.bindings:
            raise ValueError("consumer account requires at least one binding")
        if any(
            type(binding) is not FinlandStructuralReplaceConsumerBinding
            for binding in self.bindings
        ):
            raise TypeError("bindings must be FinlandStructuralReplaceConsumerBinding")
        orders = tuple(binding.attempt_order for binding in self.bindings)
        if orders != tuple(range(len(self.bindings))):
            raise ValueError("bindings must be contiguous source order starting at 0")
        labels = [binding.label for binding in self.bindings]
        if len(set(labels)) != len(labels):
            raise ValueError("binding labels must remain distinct in source order")
        _require_hash(self.expected_before_state_root, "expected_before_state_root")
        _require_hash(
            self.transition_context_before_state_root,
            "transition_context_before_state_root",
        )
        if (
            type(self.transition_context_initial_state_revision) is not int
            or self.transition_context_initial_state_revision < 0
        ):
            raise TypeError(
                "transition_context_initial_state_revision must be a non-negative int"
            )
        _require_hash(self.folded_after_state_root, "folded_after_state_root")
        if self.folded_after_node_count is not None and (
            type(self.folded_after_node_count) is not int or self.folded_after_node_count < 1
        ):
            raise TypeError("folded_after_node_count must be a positive int when present")
        if type(self.covered_target_paths) is not tuple:
            raise TypeError("covered_target_paths must be a tuple")
        if self.coverage_total != len(self.bindings):
            raise ValueError("coverage_total must equal binding count")
        folded = sum(1 for binding in self.bindings if binding.terminal in _FOLDABLE_TERMINALS)
        if folded != self.coverage_folded:
            raise ValueError("coverage_folded must match foldable terminals")
        if self.coverage_folded + self.coverage_residual != self.coverage_total:
            raise ValueError("consumer coverage must partition the population")
        if len(self.covered_target_paths) != self.coverage_folded:
            raise ValueError("covered_target_paths must match foldable binding count")
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _ACCOUNT_DOMAIN,
                {
                    "transition_population_root": self.transition_population_root,
                    "member_effect_population_root": self.member_effect_population_root,
                    "attempt_population_root": self.attempt_population_root,
                    "affected_work_id": self.affected_work_id,
                    "binding_roots": [binding.binding_root for binding in self.bindings],
                    "expected_before_state_root": self.expected_before_state_root,
                    "transition_context_before_state_root": (
                        self.transition_context_before_state_root
                    ),
                    "transition_context_initial_state_revision": (
                        self.transition_context_initial_state_revision
                    ),
                    "folded_after_state_root": self.folded_after_state_root,
                    "folded_after_node_count": self.folded_after_node_count,
                    "covered_target_paths": [
                        _path_json(path) for path in self.covered_target_paths
                    ],
                    "coverage_total": self.coverage_total,
                    "coverage_folded": self.coverage_folded,
                    "coverage_residual": self.coverage_residual,
                    "rule_id": FINLAND_STRUCTURAL_REPLACE_CONSUMER_RULE_ID,
                },
            ),
        )


def _binding_from_outcome(
    outcome: FinlandStructuralReplaceTransitionOutcome,
) -> FinlandStructuralReplaceConsumerBinding:
    if type(outcome) is not FinlandStructuralReplaceTransitionOutcome:
        raise TypeError("outcome must be exactly FinlandStructuralReplaceTransitionOutcome")
    return FinlandStructuralReplaceConsumerBinding(
        attempt_order=outcome.attempt_order,
        label=outcome.label,
        outcome_root=outcome.outcome_root,
        member_identity=outcome.member_identity,
        member_effect_root=outcome.member_effect_root,
        attempt_root=outcome.attempt_root,
        admission_decision_root=outcome.admission_decision_root,
        operation_identity=outcome.operation_identity,
        transaction_identity=outcome.transaction_identity,
        declared_target_path=outcome.declared_target_path,
        resolved_target_path=outcome.resolved_target_path,
        before_state_root=outcome.before_state_root,
        after_state_root=outcome.after_state_root,
        terminal=outcome.terminal,
        receipt_root=outcome.receipt_root,
        audit_root=outcome.audit_root,
        boundary_root=outcome.boundary_root,
    )


def _expected_folded_after_root(
    population: FinlandStructuralReplaceTransitionPopulation,
) -> str:
    """Derive the fold commitment from sealed outcomes in source order."""

    expected = population.outcomes[0].before_state_root
    for outcome in population.outcomes:
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
            expected = outcome.after_state_root
        elif outcome.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
            expected = outcome.after_state_root
        else:
            # Residual terminal: fold commitment stays on the last sealed
            # positive commitment; host must fail-loud before treating residuals
            # as permission to fall back to ResolvedOp authority.
            continue
    return expected


def consume_finland_structural_replace_transition_outcomes(
    *,
    sealed_population: FinlandStructuralReplaceTransitionPopulation,
    attempt_population: FinlandReplaceAttemptPopulation,
    fold_state: IRNode | None,
    expected_before_state_root: str,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    live_witnesses: FinlandStructuralReplaceTransitionLiveWitnessPopulation,
    transition_context: FinlandStructuralReplaceTransitionContext,
) -> FinlandStructuralReplaceConsumerAccount:
    """Bind sealed outcomes in source order for maintained fold installation.

    Revalidates the sealed population independently, joins the exclusive fold
    IR root to the sealed after-commitment, and returns a non-authorizing
    consumer account.  Does not call the transition builder or a ``ResolvedOp``
    codec.
    """

    from lawvm.finland.structural_replace_transition_check import (
        check_finland_structural_replace_transition_population,
    )

    if type(sealed_population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError(
            "sealed_population must be exactly FinlandStructuralReplaceTransitionPopulation"
        )
    expected_before_state_root = _require_hash(
        expected_before_state_root,
        "expected_before_state_root",
    )
    if type(transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "transition_context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    if expected_before_state_root != transition_context.before_state_root:
        raise ValueError("consumer expected before-state does not join trusted context")
    check_finland_structural_replace_transition_population(sealed_population)

    if type(attempt_population) is not FinlandReplaceAttemptPopulation:
        raise TypeError("consumer requires the exact typed attempt population")
    check_finland_replace_attempt_population(attempt_population)
    if attempt_population.population_root != sealed_population.attempt_population_root:
        raise ValueError("consumer attempt population root does not join transition population")

    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise ValueError("consumer requires the exact member-effect population")
    check_finland_amendment_member_effect_population(member_effect_population)
    if member_effect_population.population_root != sealed_population.member_effect_population_root:
        raise ValueError("consumer member population root does not join transition population")
    if member_effect_population.request.affected_work_id != sealed_population.affected_work_id:
        raise ValueError("consumer member population work id does not join transition population")
    if len(member_effect_population.members) != len(sealed_population.outcomes):
        raise ValueError("consumer member population cardinality differs from outcomes")
    if attempt_population.member_effect_population_root != member_effect_population.population_root:
        raise ValueError("consumer attempt population does not join member population")
    if attempt_population.affected_work_id != sealed_population.affected_work_id:
        raise ValueError("consumer attempt population work id does not join transition population")
    if len(attempt_population.attempts) != len(sealed_population.outcomes):
        raise ValueError("consumer attempt population cardinality differs from outcomes")
    for order, (member, outcome) in enumerate(
        zip(member_effect_population.members, sealed_population.outcomes, strict=True)
    ):
        if (
            outcome.attempt_order != order
            or outcome.label != member.label
            or outcome.member_identity != member.member_identity
            or outcome.member_effect_root != member.effect_root
        ):
            raise ValueError("consumer member population does not join source-order outcome")
        attempt = attempt_population.attempts[order]
        check_finland_structural_replace_outcome_against_attempt(
            member=member,
            outcome=outcome,
            attempt=attempt,
            affected_work_id=sealed_population.affected_work_id,
        )
    check_finland_structural_replace_transition_sequence(
        population=sealed_population,
        attempt_population=attempt_population,
        context=transition_context,
    )

    if type(live_witnesses) is not FinlandStructuralReplaceTransitionLiveWitnessPopulation:
        raise ValueError("consumer requires the exact live witness population")
    if (
        live_witnesses.member_effect_population_root
        != member_effect_population.population_root
        or live_witnesses.affected_work_id != sealed_population.affected_work_id
    ):
        raise ValueError("consumer live witness population does not join member population")

    first = sealed_population.outcomes[0]
    if first.before_state_root != expected_before_state_root:
        raise ValueError(
            "consumer before-state must join the sealed first-outcome before commitment"
        )

    bindings = tuple(_binding_from_outcome(outcome) for outcome in sealed_population.outcomes)
    for index in range(1, len(bindings)):
        prior = bindings[index - 1]
        current = bindings[index]
        if prior.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
            if current.before_state_root != prior.after_state_root:
                raise ValueError(
                    "consumer sequential witness broken: later before-state must "
                    "equal prior applied after-state"
                )
        elif prior.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
            if current.before_state_root != prior.before_state_root:
                raise ValueError(
                    "consumer sequential witness broken: no_write must leave later "
                    "before-state on the same commitment"
                )

    if sealed_population.coverage_residual != 0:
        raise ValueError(
            "consumer refuses residual sealed terminals: missing/rejected outcomes "
            "are fail-loud stops, not permission to fall back to ResolvedOp authority"
        )

    foldable_orders = tuple(
        outcome.attempt_order
        for outcome in sealed_population.outcomes
        if outcome.terminal in _FOLDABLE_TERMINALS
    )
    witness_orders = tuple(witness.attempt_order for witness in live_witnesses.witnesses)
    if witness_orders != foldable_orders:
        raise ValueError("consumer live witnesses are missing, extra, or out of source order")

    witnesses_by_order = {
        witness.attempt_order: witness for witness in live_witnesses.witnesses
    }
    for member, outcome in zip(
        member_effect_population.members,
        sealed_population.outcomes,
        strict=True,
    ):
        if outcome.terminal not in _FOLDABLE_TERMINALS:
            continue
        witness = witnesses_by_order.get(outcome.attempt_order)
        if witness is None:
            raise ValueError("consumer foldable outcome lacks its live witness")
        if witness.attempt != attempt_population.attempts[outcome.attempt_order]:
            raise ValueError("consumer live witness attempt does not join typed attempt")
        check_finland_exact_replace_live_witness(
            member=member,
            outcome=outcome,
            before_tree=witness.before_snapshot.to_ir_node(),
            after_tree=witness.after_snapshot.to_ir_node(),
            live_witness=witness,
        )

    expected_after = _expected_folded_after_root(sealed_population)
    folded_count: int | None = None
    if fold_state is None:
        if expected_after != expected_before_state_root:
            raise ValueError(
                "consumer fold_state missing while sealed outcomes claim a state change"
            )
        folded_after = expected_before_state_root
    else:
        if type(fold_state) is not IRNode:
            raise TypeError("fold_state must be exactly IRNode when present")
        try:
            fold_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=fold_state)
        except (IRStateSnapshotError, TypeError, ValueError) as error:
            raise ValueError(f"consumer fold_state snapshot failed: {error}") from error
        folded_after = fold_snapshot.snapshot_root
        folded_count = fold_snapshot.node_count
        if folded_after != expected_after:
            raise ValueError(
                "consumer fold_state root does not join the sealed after commitment"
            )

    covered: list[tuple[tuple[str, str], ...]] = []
    for binding in bindings:
        if binding.terminal not in _FOLDABLE_TERMINALS:
            continue
        path = binding.resolved_target_path
        if type(path) is not tuple or not path:
            raise ValueError("foldable binding requires a resolved legal target path")
        covered.append(path)

    account = FinlandStructuralReplaceConsumerAccount(
        transition_population_root=sealed_population.population_root,
        member_effect_population_root=sealed_population.member_effect_population_root,
        attempt_population_root=sealed_population.attempt_population_root,
        affected_work_id=sealed_population.affected_work_id,
        bindings=bindings,
        expected_before_state_root=expected_before_state_root,
        transition_context_before_state_root=transition_context.before_state_root,
        transition_context_initial_state_revision=transition_context.initial_state_revision,
        folded_after_state_root=folded_after,
        folded_after_node_count=folded_count,
        covered_target_paths=tuple(covered),
        coverage_total=len(bindings),
        coverage_folded=len(covered),
        coverage_residual=0,
    )
    if account.authorizes_mutation or account.replay_authorized:
        raise RuntimeError("consumer account must remain nonauthorizing")
    if account.grants_execution_permit:
        raise RuntimeError("consumer account must not grant permits")
    return account


def resolved_op_covered_by_structural_replace_consumer(
    rop: "ResolvedOp",
    account: FinlandStructuralReplaceConsumerAccount,
) -> bool:
    """Return whether a ResolvedOp target path joins a sealed consumer binding.

    Path join only — label equality alone never selects.  After selected-family
    ResolvedOp deletion, production must not construct covered rows; this
    predicate exists so the host can fail loud on reconstruction leaks.  It
    does not authorize mutation from the ResolvedOp.
    """

    if type(account) is not FinlandStructuralReplaceConsumerAccount:
        raise TypeError("account must be exactly FinlandStructuralReplaceConsumerAccount")
    address = rop.resolved_target_address
    if address is None:
        return False
    path = address.path
    if type(path) is not tuple or not path:
        return False
    return path in account.covered_target_paths


def reject_selected_family_resolved_op_reconstruction(
    resolved: list["ResolvedOp"],
    account: FinlandStructuralReplaceConsumerAccount,
) -> list["ResolvedOp"]:
    """Fail loud if any ResolvedOp targets a sealed selected-family path.

    Selected-family exact whole-section REPLACE must not mint or reconstruct
    ResolvedOp after deletion.  Returns ``resolved`` unchanged when no covered
    path appears (ordinary other-family ops may remain).  Does not authorize
    mutation and does not expand refuse catalogues as a substitute for mint
    deletion.
    """

    if type(account) is not FinlandStructuralReplaceConsumerAccount:
        raise TypeError("account must be exactly FinlandStructuralReplaceConsumerAccount")
    for rop in resolved:
        if resolved_op_covered_by_structural_replace_consumer(rop, account):
            raise ValueError(
                "FI_SELECTED_FAMILY_RESOLVEDOP_RECONSTRUCTION: selected-family "
                "ResolvedOp must not be constructed or reconstructed after "
                "sealed transition consumer deletion; sealed outcomes are the "
                "sole semantic owner for that family"
            )
    return resolved
