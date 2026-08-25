"""Finland-local phase-local admission for exact-prestate-bound Replace attempts.

Consumes a closed member-effect population and exact-prestate bindings, then
emits one ephemeral, process-local, non-portable admission decision per attempt.
Admission decides whether **this** mutation may proceed in this process phase;
it does not mint a portable permit, persist a capability, activate serving, or
mutate legal state.

Reuses Core ``apply_seam`` phase-local admission vocabulary
(``PhaseLocalAdmissionMode``, decision fields, proof-naming discipline).
``ExecutionAuthorization`` may appear only as non-granting observation input.
"""


from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.apply_seam import PhaseLocalAdmissionMode
from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.ir import IRNode
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.tree_ops import replace_at
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    bind_finland_exact_prestate,
)
from lawvm.substrate.roots import leaf_hash

_ATTEMPT_DOMAIN = "fi.replace_attempt_account.v1"
_POPULATION_DOMAIN = "fi.replace_attempt_population.v1"
_ADMISSION_DOMAIN = "fi.replace_attempt_phase_local_admission.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID = (
    "fi.replace_attempt.phase_local_admission.exact_prestate.v1"
)

_NON_POSITIVE_EXACT_BINDING_TERMINALS = frozenset(
    {
        FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE,
        FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS,
    }
)

class FinlandReplaceAttemptTerminal(StrEnum):
    """Exclusive total terminal for one Replace prestate/admission attempt."""

    APPLIED_CANDIDATE_SELECTED = "applied_candidate_selected"
    NO_WRITE = "no_write"
    BINDING_REJECTED = "binding_rejected"
    ADMISSION_REJECTED = "admission_rejected"
    FAILED_BEFORE = "failed_before"
    FAILED_AFTER_DURING_AUDIT = "failed_after_during_audit"
    UNAVAILABLE = "unavailable"


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


@dataclass(frozen=True, slots=True)
class FinlandPhaseLocalAdmissionDecision:
    """Ephemeral process-local admission decision for one bound attempt.

    Mirrors Core ``PhaseLocalAdmissionDecision`` fields (admitted, rule_id,
    reason_code, required_proofs) without serializing a portable permit.
    """

    admitted: bool
    rule_id: str
    reason_code: str
    required_proofs: tuple[str, ...]
    mode: PhaseLocalAdmissionMode
    decision_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.admitted) is not bool:
            raise TypeError("admitted must be exactly bool")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("phase-local admission decision requires a rule_id")
        if type(self.reason_code) is not str or not self.reason_code.strip():
            raise ValueError("phase-local admission decision requires a reason_code")
        if type(self.required_proofs) is not tuple:
            raise TypeError("required_proofs must be exactly tuple")
        if any(type(proof) is not str or not proof.strip() for proof in self.required_proofs):
            raise ValueError("phase-local admission required proofs must be non-empty")
        if not self.admitted and not self.required_proofs:
            raise ValueError(
                "rejected phase-local admission requires missing required_proofs"
            )
        if self.mode not in ("off", "observe", "block"):
            raise ValueError("phase-local admission mode must be off|observe|block")
        object.__setattr__(
            self,
            "decision_root",
            leaf_hash(
                _ADMISSION_DOMAIN,
                {
                    "admitted": self.admitted,
                    "rule_id": self.rule_id,
                    "reason_code": self.reason_code,
                    "required_proofs": list(self.required_proofs),
                    "mode": self.mode,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandReplaceAttemptAccount:
    """One sequential Replace attempt: exact-prestate binding + phase-local admission."""

    attempt_order: int
    label: str
    member_identity: str
    member_effect_root: str
    binding: FinlandExactPrestateBinding
    admission: FinlandPhaseLocalAdmissionDecision | None
    before_state_root: str
    after_state_root: str
    terminal: FinlandReplaceAttemptTerminal
    detail: str
    attempt_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
        if type(self.label) is not str or not self.label:
            raise ValueError("attempt label must be non-empty text")
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.member_effect_root, "member_effect_root")
        if type(self.binding) is not FinlandExactPrestateBinding:
            raise TypeError("binding must be exactly FinlandExactPrestateBinding")
        if self.binding.label != self.label:
            raise ValueError("attempt label must join binding label")
        if self.binding.member_identity != self.member_identity:
            raise ValueError("attempt member identity must join binding")
        if self.binding.member_effect_root != self.member_effect_root:
            raise ValueError("attempt member effect root must join binding")
        _require_hash(self.before_state_root, "before_state_root")
        _require_hash(self.after_state_root, "after_state_root")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("attempt detail must be non-empty text of at most 400 characters")
        if type(self.terminal) is not FinlandReplaceAttemptTerminal:
            raise TypeError("attempt terminal must be exactly typed")
        if self.admission is not None and type(self.admission) is not FinlandPhaseLocalAdmissionDecision:
            raise TypeError("admission must be exactly FinlandPhaseLocalAdmissionDecision")

        if self.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
            if self.admission is None or not self.admission.admitted:
                raise ValueError("applied terminal requires an admitted decision")
            if (
                self.binding.terminal
                is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
            ):
                raise ValueError("applied terminal requires candidate_selected binding")
            if self.before_state_root == self.after_state_root:
                raise ValueError("applied terminal cannot claim unchanged state")
        elif self.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
            if self.admission is None or not self.admission.admitted:
                raise ValueError("no_write requires an admitted decision")
            if self.before_state_root != self.after_state_root:
                raise ValueError("no_write requires unchanged state commitment")
            if (
                self.binding.terminal
                is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
            ):
                raise ValueError("no_write requires candidate_selected binding")
        elif self.terminal is FinlandReplaceAttemptTerminal.BINDING_REJECTED:
            if self.admission is not None:
                raise ValueError("binding_rejected cannot carry an admission decision")
            if (
                self.binding.terminal not in _NON_POSITIVE_EXACT_BINDING_TERMINALS
            ):
                raise ValueError(
                    "binding_rejected terminal requires a non-positive binding terminal"
                )
            if self.before_state_root != self.after_state_root:
                raise ValueError("binding_rejected must prove unchanged state")
        elif self.terminal is FinlandReplaceAttemptTerminal.ADMISSION_REJECTED:
            if self.admission is None or self.admission.admitted:
                raise ValueError("admission_rejected requires a rejected decision")
            if self.before_state_root != self.after_state_root:
                raise ValueError("admission_rejected must prove unchanged state")
        elif self.terminal is FinlandReplaceAttemptTerminal.FAILED_BEFORE:
            if self.admission is not None and self.admission.admitted:
                raise ValueError("failed_before cannot carry an admitted decision")
            if self.before_state_root != self.after_state_root:
                raise ValueError("failed_before must prove unchanged state")
        elif self.terminal is FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT:
            if self.before_state_root == self.after_state_root:
                raise ValueError(
                    "failed_after_during_audit cannot be relabeled as unchanged"
                )
        elif self.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE:
            if self.admission is not None and self.admission.admitted:
                raise ValueError("unavailable cannot carry an admitted decision")
            if self.before_state_root != self.after_state_root and self.before_state_root != _ZERO_HASH:
                # Unavailable with a captured before may still prove unchanged.
                if self.after_state_root != self.before_state_root:
                    raise ValueError("unavailable must not invent a divergent after-state")
        else:
            raise ValueError(f"unhandled attempt terminal {self.terminal!r}")

        object.__setattr__(
            self,
            "attempt_root",
            leaf_hash(
                _ATTEMPT_DOMAIN,
                {
                    "attempt_order": self.attempt_order,
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "binding_root": self.binding.binding_root,
                    "admission_decision_root": (
                        None if self.admission is None else self.admission.decision_root
                    ),
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "terminal": self.terminal.value,
                    "detail": self.detail,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandReplaceAttemptPopulation:
    """Ordered attempt accounts for one opted-in closed member-effect population."""

    member_effect_population_root: str
    affected_work_id: str
    attempts: tuple[FinlandReplaceAttemptAccount, ...]
    coverage_total: int
    coverage_applied_or_no_write: int
    coverage_residual: int
    population_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(
            self.member_effect_population_root,
            "member_effect_population_root",
        )
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.attempts) is not tuple or not self.attempts:
            raise ValueError("attempt population requires at least one attempt")
        if any(type(attempt) is not FinlandReplaceAttemptAccount for attempt in self.attempts):
            raise TypeError("attempts must be FinlandReplaceAttemptAccount")
        orders = tuple(attempt.attempt_order for attempt in self.attempts)
        if orders != tuple(range(len(self.attempts))):
            raise ValueError("attempts must be contiguous source order starting at 0")
        labels = [attempt.label for attempt in self.attempts]
        if len(set(labels)) != len(labels):
            raise ValueError("attempt labels must remain distinct in source order")
        if self.coverage_total != len(self.attempts):
            raise ValueError("coverage_total must equal attempt count")
        applied = sum(
            1
            for attempt in self.attempts
            if attempt.terminal
            in {
                FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
                FinlandReplaceAttemptTerminal.NO_WRITE,
            }
        )
        if applied != self.coverage_applied_or_no_write:
            raise ValueError("coverage_applied_or_no_write must match positive terminals")
        if self.coverage_applied_or_no_write + self.coverage_residual != self.coverage_total:
            raise ValueError("attempt coverage must partition the population")
        # Sequential non-atomic witness: when attempt N applied, attempt N+1
        # before-state must equal attempt N after-state.
        for index in range(1, len(self.attempts)):
            prior = self.attempts[index - 1]
            current = self.attempts[index]
            if prior.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
                if current.before_state_root != prior.after_state_root:
                    raise ValueError(
                        "sequential witness broken: later prestate must equal "
                        "prior applied after-state"
                    )
            elif prior.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
                if current.before_state_root != prior.before_state_root:
                    raise ValueError(
                        "sequential witness broken: no_write must leave later "
                        "prestate on the same commitment"
                    )
        object.__setattr__(
            self,
            "population_root",
            leaf_hash(
                _POPULATION_DOMAIN,
                {
                    "member_effect_population_root": self.member_effect_population_root,
                    "affected_work_id": self.affected_work_id,
                    "attempt_roots": [attempt.attempt_root for attempt in self.attempts],
                    "coverage_total": self.coverage_total,
                    "coverage_applied_or_no_write": self.coverage_applied_or_no_write,
                    "coverage_residual": self.coverage_residual,
                },
            ),
        )


def _admit_bound_attempt(
    *,
    member: FinlandAmendmentMemberEffect,
    binding: FinlandExactPrestateBinding,
    mode: PhaseLocalAdmissionMode,
) -> FinlandPhaseLocalAdmissionDecision:
    """Phase-local validator for one exact-prestate-bound Replace attempt."""

    required: list[str] = []
    if (
        binding.terminal
        is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        or binding.selected_candidate is None
    ):
        required.append("exact_prestate_candidate_selected")
    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        required.append("accepted_member_effect")
    intent = member.replace_intent
    if (
        type(intent) is not Replace
        or intent.kind is not IntentKind.REPLACE
        or type(intent.target) is not NodeTarget
        or member.payload is None
        or member.payload_value_root is None
        or member.replace_action_root is None
    ):
        required.append("closed_replace_body")
    if binding.member_effect_root != member.effect_root:
        required.append("member_effect_root_join")
    if binding.member_identity != member.member_identity:
        required.append("member_identity_join")
    if binding.selected_candidate is not None:
        if binding.selected_candidate.occupancy_class is not OccupancyClass.SUBSTANTIVE:
            required.append("substantive_occupancy")
        leaf = binding.selected_candidate.resolved_path[-1]
        declared_leaf = binding.declared_target_path[-1]
        if leaf != declared_leaf or leaf != ("section", binding.label):
            required.append("declared_target_path")
    if binding.prestate_snapshot_root == _ZERO_HASH:
        required.append("exact_prestate_commitment")

    if required:
        return FinlandPhaseLocalAdmissionDecision(
            admitted=False,
            rule_id=FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID,
            reason_code="phase_local_admission_proofs_missing",
            required_proofs=tuple(dict.fromkeys(required)),
            mode=mode,
        )
    return FinlandPhaseLocalAdmissionDecision(
        admitted=True,
        rule_id=FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID,
        reason_code="phase_local_admission_proofs_verified",
        required_proofs=(
            "exact_prestate_candidate_selected",
            "accepted_member_effect",
            "closed_replace_body",
            "member_effect_root_join",
            "member_identity_join",
            "substantive_occupancy",
            "declared_target_path",
            "exact_prestate_commitment",
        ),
        mode=mode,
    )


def _dry_run_after_state(
    *,
    before_snapshot: ImmutableIRStateSnapshot,
    member: FinlandAmendmentMemberEffect,
    resolved_path: tuple[tuple[str, str], ...],
) -> tuple[ImmutableIRStateSnapshot | None, str]:
    """Project a candidate after-state without mutating the live serving tree."""

    if member.payload is None:
        return None, "closed Replace payload is unavailable for dry-run audit"
    if type(resolved_path) is not tuple or not resolved_path:
        return None, "resolved target path is unavailable for dry-run audit"
    try:
        before_tree = before_snapshot.to_ir_node()
        after_tree = replace_at(
            before_tree,
            resolved_path,
            member.payload,
        )
        after_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=after_tree)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        return None, (detail[:200] if detail else "dry-run after-state audit failed")
    if after_snapshot.snapshot_root != after_snapshot.recompute_root():
        return None, "dry-run after-state root is not reproducible"
    return after_snapshot, "dry-run after-state captured"


def build_finland_replace_attempt(
    *,
    member: FinlandAmendmentMemberEffect,
    attempt_order: int,
    affected_work_id: str,
    immediate_state: IRNode | None,
    state_revision: int,
    admission_mode: PhaseLocalAdmissionMode = "observe",
) -> FinlandReplaceAttemptAccount:
    """Build one attempt account: bind exact prestate, then phase-local admit."""

    binding = bind_finland_exact_prestate(
        member=member,
        affected_work_id=affected_work_id,
        immediate_state=immediate_state,
        state_revision=state_revision,
        attempt_order=attempt_order,
    )
    before_root = binding.prestate_snapshot_root

    if binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE:
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=None,
            before_state_root=before_root,
            after_state_root=before_root,
            terminal=FinlandReplaceAttemptTerminal.UNAVAILABLE,
            detail=binding.detail,
        )
    if binding.terminal in _NON_POSITIVE_EXACT_BINDING_TERMINALS:
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=None,
            before_state_root=before_root,
            after_state_root=before_root,
            terminal=FinlandReplaceAttemptTerminal.BINDING_REJECTED,
            detail=binding.detail,
        )
    if (
        binding.terminal
        is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        or type(immediate_state) is not IRNode
        or binding.selected_candidate is None
    ):
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=None,
            before_state_root=before_root,
            after_state_root=before_root,
            terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="binding did not yield a selectable candidate before admission",
        )

    selected_path = binding.selected_candidate.resolved_path

    try:
        before_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=immediate_state)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=None,
            before_state_root=before_root,
            after_state_root=before_root,
            terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=(detail[:200] if detail else "prestate recapture failed before admission"),
        )
    if before_snapshot.snapshot_root != before_root:
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=None,
            before_state_root=before_root,
            after_state_root=before_root,
            terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="immediate state drifted from the bound prestate commitment",
        )

    admission = _admit_bound_attempt(
        member=member,
        binding=binding,
        mode=admission_mode,
    )
    if not admission.admitted:
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=admission,
            before_state_root=before_root,
            after_state_root=before_root,
            terminal=FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
            detail=admission.reason_code,
        )

    after_snapshot, after_detail = _dry_run_after_state(
        before_snapshot=before_snapshot,
        member=member,
        resolved_path=selected_path,
    )
    if after_snapshot is None:
        # Dry-run audit failure after admission proofs: retain divergent
        # sentinel only when we cannot prove unchanged; use before_root twice
        # would falsely claim no-write. Mark failed-after with a distinct
        # forged-impossible after root derived from the failure detail.
        failed_after_root = leaf_hash(
            "fi.replace_attempt_failed_after.v1",
            {
                "before_state_root": before_root,
                "detail": after_detail,
            },
        )
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=admission,
            before_state_root=before_root,
            after_state_root=failed_after_root,
            terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            detail=after_detail,
        )

    after_root = after_snapshot.snapshot_root
    if after_root == before_root:
        return FinlandReplaceAttemptAccount(
            attempt_order=attempt_order,
            label=member.label,
            member_identity=member.member_identity,
            member_effect_root=member.effect_root,
            binding=binding,
            admission=admission,
            before_state_root=before_root,
            after_state_root=after_root,
            terminal=FinlandReplaceAttemptTerminal.NO_WRITE,
            detail="admitted Replace is benign idempotent against exact prestate",
        )
    return FinlandReplaceAttemptAccount(
        attempt_order=attempt_order,
        label=member.label,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        binding=binding,
        admission=admission,
        before_state_root=before_root,
        after_state_root=after_root,
        terminal=FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
        detail="admitted Replace selected; dry-run after-state retained (non-serving)",
    )


def build_finland_replace_attempt_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    admission_mode: PhaseLocalAdmissionMode = "observe",
) -> FinlandReplaceAttemptPopulation:
    """Build sequential attempt accounts for one closed member-effect population.

    When an earlier attempt is ``applied_candidate_selected``, the next attempt
    binds against that dry-run after-state.  The live serving tree is never
    mutated.  No group carrier implies atomicity.
    """

    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "member_effect_population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    affected_work_id = member_effect_population.request.affected_work_id
    current_state = immediate_state
    current_revision = state_revision
    attempts: list[FinlandReplaceAttemptAccount] = []
    for order, member in enumerate(member_effect_population.members):
        attempt = build_finland_replace_attempt(
            member=member,
            attempt_order=order,
            affected_work_id=affected_work_id,
            immediate_state=current_state,
            state_revision=current_revision,
            admission_mode=admission_mode,
        )
        attempts.append(attempt)
        if (
            attempt.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED
            and type(current_state) is IRNode
            and member.payload is not None
            and attempt.binding.selected_candidate is not None
        ):
            try:
                before_snapshot = ImmutableIRStateSnapshot(
                    exclusively_owned_root=current_state
                )
                after_snapshot, _ = _dry_run_after_state(
                    before_snapshot=before_snapshot,
                    member=member,
                    resolved_path=attempt.binding.selected_candidate.resolved_path,
                )
            except (IRStateSnapshotError, TypeError, ValueError):
                after_snapshot = None
            if (
                after_snapshot is not None
                and after_snapshot.snapshot_root == attempt.after_state_root
            ):
                current_state = after_snapshot.to_ir_node()
                current_revision = current_revision + 1
        # NO_WRITE and rejects leave current_state unchanged.
    applied = sum(
        1
        for attempt in attempts
        if attempt.terminal
        in {
            FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
            FinlandReplaceAttemptTerminal.NO_WRITE,
        }
    )
    return FinlandReplaceAttemptPopulation(
        member_effect_population_root=member_effect_population.population_root,
        affected_work_id=affected_work_id,
        attempts=tuple(attempts),
        coverage_total=len(attempts),
        coverage_applied_or_no_write=applied,
        coverage_residual=len(attempts) - applied,
    )


def observe_finland_replace_attempt_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    admission_mode: PhaseLocalAdmissionMode = "observe",
) -> FinlandReplaceAttemptPopulation:
    """Observation-only builder with production-path checker liveness."""

    population = build_finland_replace_attempt_population(
        member_effect_population=member_effect_population,
        immediate_state=immediate_state,
        state_revision=state_revision,
        admission_mode=admission_mode,
    )
    from lawvm.finland.phase_local_admission_check import (
        check_finland_replace_attempt_population,
    )

    check_finland_replace_attempt_population(population)
    if population.authorizes_mutation or population.replay_authorized:
        raise RuntimeError("replace-attempt population must remain nonauthorizing")
    return population
