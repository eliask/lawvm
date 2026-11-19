"""Finland-local phase-local admission for one Replace transaction.

The private gate is evaluated inside the structural transaction immediately
before its one witnessed write.  This module owns only the ephemeral decision
shape and the post-transaction attempt evidence; it never retains a positive
admission for later replay or mutation.

Reuses Core ``apply_seam`` phase-local admission vocabulary
(``PhaseLocalAdmissionMode``, decision fields, proof-naming discipline).
``ExecutionAuthorization`` may appear only as non-granting observation input.
"""


from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar

from lawvm.core.apply_seam import PhaseLocalAdmissionMode
from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.occupancy import OccupancyClass
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    FinlandPlannedExactSectionReplaceSubject,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceIdempotenceAccount,
    FinlandExactReplaceIdempotenceTerminal,
)
from lawvm.substrate.roots import leaf_hash

_ATTEMPT_DOMAIN = "fi.replace_attempt_account.v3"
_POPULATION_DOMAIN = "fi.replace_attempt_population.v3"
_ADMISSION_DOMAIN = "fi.replace_attempt_phase_local_admission.v3"
_ADMISSION_ATTEMPT_DOMAIN = "fi.replace_admission_attempt_account.v3"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID = (
    "fi.replace_attempt.phase_local_admission.exact_prestate.v2"
)

_NON_POSITIVE_EXACT_BINDING_TERMINALS = frozenset(
    {
        FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE,
        FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS,
    }
)

class FinlandReplaceAttemptTerminal(Enum):
    """Exclusive total terminal for one Replace prestate/admission attempt."""

    APPLIED_CANDIDATE_SELECTED = "applied_candidate_selected"
    NO_WRITE = "no_write"
    BINDING_REJECTED = "binding_rejected"
    ADMISSION_REJECTED = "admission_rejected"
    ADMISSION_WITHHELD = "admission_withheld"
    ADMISSION_UNAVAILABLE = "admission_unavailable"
    ADMISSION_CONTRADICTED = "admission_contradicted"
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

    Preserves Core phase-local reason/proof discipline while retaining the
    closed Finland-local negative species; it is not a portable permit.
    """

    subject: FinlandPlannedExactSectionReplaceSubject
    terminal: "FinlandAdmissionAttemptTerminal"
    rule_id: str
    reason_code: str
    required_proofs: tuple[str, ...]
    mode: PhaseLocalAdmissionMode
    decision_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandPlannedExactSectionReplaceSubject:
            raise TypeError("admission decision subject must be exactly typed")
        if type(self.terminal) is not FinlandAdmissionAttemptTerminal:
            raise TypeError("admission terminal must be exactly typed")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("phase-local admission decision requires a rule_id")
        if type(self.reason_code) is not str or not self.reason_code.strip():
            raise ValueError("phase-local admission decision requires a reason_code")
        if type(self.required_proofs) is not tuple:
            raise TypeError("required_proofs must be exactly tuple")
        if any(type(proof) is not str or not proof.strip() for proof in self.required_proofs):
            raise ValueError("phase-local admission required proofs must be non-empty")
        if self.terminal is not FinlandAdmissionAttemptTerminal.ADMITTED and not self.required_proofs:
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
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.subject.transition_instant,
                    "terminal": self.terminal.value,
                    "rule_id": self.rule_id,
                    "reason_code": self.reason_code,
                    "required_proofs": list(self.required_proofs),
                    "mode": self.mode,
                },
            ),
        )

    @property
    def admitted(self) -> bool:
        return self.terminal is FinlandAdmissionAttemptTerminal.ADMITTED


class FinlandAdmissionAttemptTerminal(Enum):
    """Recorded result of one stack-local admission evaluation."""

    ADMITTED = "admitted"
    REJECTED = "rejected"
    WITHHELD = "withheld"
    UNAVAILABLE = "unavailable"
    CONTRADICTED = "contradicted"


@dataclass(frozen=True, slots=True)
class FinlandAdmissionAttemptAccount:
    """Detached, nonauthorizing account of one evaluated admission subject."""

    subject: FinlandPlannedExactSectionReplaceSubject
    terminal: FinlandAdmissionAttemptTerminal
    rule_id: str
    mode: PhaseLocalAdmissionMode
    reason_code: str
    required_proofs: tuple[str, ...]
    member_identity: str
    member_effect_root: str
    binding_root: str
    prestate_snapshot_root: str
    operation_identity: str
    transaction_identity: str
    decision_root: str
    evidence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandPlannedExactSectionReplaceSubject:
            raise TypeError("admission attempt subject must be exactly typed")
        if type(self.terminal) is not FinlandAdmissionAttemptTerminal:
            raise TypeError("admission attempt terminal must be exactly typed")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("admission attempt requires a rule_id")
        if self.mode not in ("off", "observe", "block"):
            raise ValueError("admission attempt mode must be off|observe|block")
        if type(self.reason_code) is not str or not self.reason_code.strip():
            raise ValueError("admission attempt requires a reason_code")
        if type(self.required_proofs) is not tuple or not self.required_proofs:
            raise ValueError("admission attempt requires proof facts")
        if any(type(proof) is not str or not proof.strip() for proof in self.required_proofs):
            raise ValueError("admission attempt proofs must be non-empty text")
        for field_name, value in (
            ("member_identity", self.member_identity),
            ("member_effect_root", self.member_effect_root),
            ("binding_root", self.binding_root),
            ("prestate_snapshot_root", self.prestate_snapshot_root),
            ("operation_identity", self.operation_identity),
            ("transaction_identity", self.transaction_identity),
            ("decision_root", self.decision_root),
        ):
            _require_hash(value, field_name)
        expected_decision = leaf_hash(
            _ADMISSION_DOMAIN,
            {
                "subject_root": self.subject.subject_root,
                "transition_instant": self.subject.transition_instant,
                "terminal": self.terminal.value,
                "rule_id": self.rule_id,
                "reason_code": self.reason_code,
                "required_proofs": list(self.required_proofs),
                "mode": self.mode,
            },
        )
        if expected_decision != self.decision_root:
            raise ValueError("admission attempt decision_root does not recompute")
        object.__setattr__(
            self,
            "evidence_root",
            leaf_hash(
                _ADMISSION_ATTEMPT_DOMAIN,
                {
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.subject.transition_instant,
                    "terminal": self.terminal.value,
                    "rule_id": self.rule_id,
                    "mode": self.mode,
                    "reason_code": self.reason_code,
                    "required_proofs": list(self.required_proofs),
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "binding_root": self.binding_root,
                    "prestate_snapshot_root": self.prestate_snapshot_root,
                    "operation_identity": self.operation_identity,
                    "transaction_identity": self.transaction_identity,
                    "decision_root": self.decision_root,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandReplaceAttemptAccount:
    """Evidence for one transaction-local Replace attempt.

    The retained admission-attempt account records that a stack-local gate was
    evaluated; it is evidence only and cannot be converted back into a gate.
    The after-state is populated only from the witnessed transaction result,
    never from a dry run or a second semantic executor.
    """

    subject: FinlandPlannedExactSectionReplaceSubject
    attempt_order: int
    label: str
    member_identity: str
    member_effect_root: str
    binding: FinlandExactPrestateBinding
    admission_attempt: FinlandAdmissionAttemptAccount | None
    before_state_root: str
    after_state_root: str
    terminal: FinlandReplaceAttemptTerminal
    detail: str
    candidate_after_state_root: str | None = None
    idempotence_account: FinlandExactReplaceIdempotenceAccount | None = None
    attempt_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandPlannedExactSectionReplaceSubject:
            raise TypeError("attempt subject must be exactly typed")
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
        if type(self.label) is not str or not self.label:
            raise ValueError("attempt label must be non-empty text")
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.member_effect_root, "member_effect_root")
        if type(self.binding) is not FinlandExactPrestateBinding:
            raise TypeError("binding must be exactly FinlandExactPrestateBinding")
        if self.binding.subject != self.subject:
            raise ValueError("attempt subject does not join binding")
        if self.binding.label != self.label:
            raise ValueError("attempt label must join binding label")
        if self.binding.member_identity != self.member_identity:
            raise ValueError("attempt member identity must join binding")
        if self.binding.member_effect_root != self.member_effect_root:
            raise ValueError("attempt member effect root must join binding")
        declared_target = tuple(self.subject.target.address.path)
        if self.binding.declared_target_path != declared_target:
            raise ValueError("attempt binding target must join planned subject")
        if (
            self.binding.selected_candidate is not None
            and (
                self.binding.selected_candidate.resolved_path
                != declared_target
                or self.binding.selected_candidate.declared_target_path
                != declared_target
            )
        ):
            raise ValueError(
                "attempt selected canonical address must equal declared target"
            )
        _require_hash(self.before_state_root, "before_state_root")
        _require_hash(self.after_state_root, "after_state_root")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("attempt detail must be non-empty text of at most 400 characters")
        if type(self.terminal) is not FinlandReplaceAttemptTerminal:
            raise TypeError("attempt terminal must be exactly typed")
        if self.admission_attempt is not None and type(
            self.admission_attempt
        ) is not FinlandAdmissionAttemptAccount:
            raise TypeError("admission_attempt must be exactly typed")
        if self.admission_attempt is not None:
            if self.admission_attempt.subject != self.subject:
                raise ValueError("admission attempt subject does not join attempt")
            if self.admission_attempt.member_identity != self.member_identity:
                raise ValueError("admission attempt does not join member identity")
            if self.admission_attempt.member_effect_root != self.member_effect_root:
                raise ValueError("admission attempt does not join member effect")
            if self.admission_attempt.binding_root != self.binding.binding_root:
                raise ValueError("admission attempt does not join binding")
            if self.admission_attempt.prestate_snapshot_root != self.binding.prestate_snapshot_root:
                raise ValueError("admission attempt does not join prestate")
            if self.admission_attempt.operation_identity != self.binding.operation_identity:
                raise ValueError("admission attempt does not join operation")
            if self.admission_attempt.transaction_identity != self.binding.transaction_identity:
                raise ValueError("admission attempt does not join transaction")
        if self.candidate_after_state_root is not None:
            _require_hash(self.candidate_after_state_root, "candidate_after_state_root")
        if (
            self.idempotence_account is not None
            and type(self.idempotence_account) is not FinlandExactReplaceIdempotenceAccount
        ):
            raise TypeError("idempotence_account must be exactly typed")
        if self.idempotence_account is not None:
            account = self.idempotence_account
            if account.member_identity != self.member_identity:
                raise ValueError("idempotence account does not join attempt member")
            if account.member_effect_root != self.member_effect_root:
                raise ValueError("idempotence account does not join attempt effect")
            if account.operation_identity != self.binding.operation_identity:
                raise ValueError("idempotence account does not join attempt operation")
            if account.admission_decision_root != self.admission_decision_root:
                raise ValueError("idempotence account does not join attempt admission decision")
            if account.committed_prestate_root != self.before_state_root:
                raise ValueError("idempotence account does not join attempt prestate")
            if account.observed_after_state_root != self.after_state_root:
                if self.candidate_after_state_root != account.observed_after_state_root:
                    raise ValueError("idempotence account does not join attempt after-state")
            selected = self.binding.selected_candidate
            if selected is None:
                raise ValueError("idempotence account requires a selected candidate")
            if account.selected_candidate_root != selected.candidate_root:
                raise ValueError("idempotence account does not join selected candidate")
            if account.selected_target_path != selected.resolved_path:
                raise ValueError("idempotence account does not join selected target path")

        if self.terminal is FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED:
            if self.idempotence_account is not None:
                raise ValueError("applied terminal cannot carry idempotence evidence")
            if (
                self.admission_attempt is None
                or self.admission_attempt.terminal
                is not FinlandAdmissionAttemptTerminal.ADMITTED
            ):
                raise ValueError("applied terminal requires an admitted admission attempt")
            if (
                self.binding.terminal
                is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
            ):
                raise ValueError("applied terminal requires candidate_selected binding")
            if self.before_state_root == self.after_state_root:
                raise ValueError("applied terminal cannot claim unchanged state")
            if self.candidate_after_state_root is not None:
                raise ValueError("applied terminal cannot carry candidate after evidence")
        elif self.terminal is FinlandReplaceAttemptTerminal.NO_WRITE:
            if (
                self.admission_attempt is None
                or self.admission_attempt.terminal
                is not FinlandAdmissionAttemptTerminal.ADMITTED
            ):
                raise ValueError("no_write requires an admitted admission attempt")
            if self.before_state_root != self.after_state_root:
                raise ValueError("no_write requires unchanged state commitment")
            if (
                self.binding.terminal
                is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
            ):
                raise ValueError("no_write requires candidate_selected binding")
            if self.candidate_after_state_root is not None:
                raise ValueError("no_write cannot carry candidate after evidence")
            if (
                self.idempotence_account is None
                or self.idempotence_account.terminal
                is not FinlandExactReplaceIdempotenceTerminal.PROVED
            ):
                raise ValueError("no_write requires a proved exact Replace idempotence account")
        elif self.terminal is FinlandReplaceAttemptTerminal.BINDING_REJECTED:
            if self.admission_attempt is not None:
                raise ValueError("binding_rejected cannot carry admission evidence")
            if self.binding.terminal not in _NON_POSITIVE_EXACT_BINDING_TERMINALS:
                raise ValueError(
                    "binding_rejected terminal requires a non-positive binding terminal"
                )
            if self.before_state_root != self.after_state_root:
                raise ValueError("binding_rejected must prove unchanged state")
            if self.candidate_after_state_root is not None:
                raise ValueError("binding_rejected cannot carry candidate after evidence")
        elif self.terminal in {
            FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
            FinlandReplaceAttemptTerminal.ADMISSION_WITHHELD,
            FinlandReplaceAttemptTerminal.ADMISSION_UNAVAILABLE,
            FinlandReplaceAttemptTerminal.ADMISSION_CONTRADICTED,
        }:
            expected_admission_terminal = {
                FinlandReplaceAttemptTerminal.ADMISSION_REJECTED: (
                    FinlandAdmissionAttemptTerminal.REJECTED
                ),
                FinlandReplaceAttemptTerminal.ADMISSION_WITHHELD: (
                    FinlandAdmissionAttemptTerminal.WITHHELD
                ),
                FinlandReplaceAttemptTerminal.ADMISSION_UNAVAILABLE: (
                    FinlandAdmissionAttemptTerminal.UNAVAILABLE
                ),
                FinlandReplaceAttemptTerminal.ADMISSION_CONTRADICTED: (
                    FinlandAdmissionAttemptTerminal.CONTRADICTED
                ),
            }[self.terminal]
            if (
                self.admission_attempt is None
                or self.admission_attempt.terminal
                is not expected_admission_terminal
            ):
                raise ValueError(
                    "non-admitted attempt does not join its admission terminal"
                )
            if self.before_state_root != self.after_state_root:
                raise ValueError("non-admitted attempt must prove unchanged state")
            if self.candidate_after_state_root is not None:
                raise ValueError(
                    "non-admitted attempt cannot carry candidate after evidence"
                )
        elif self.terminal is FinlandReplaceAttemptTerminal.FAILED_BEFORE:
            if self.admission_attempt is not None:
                raise ValueError("failed_before cannot carry admission evidence")
            if self.before_state_root != self.after_state_root:
                raise ValueError("failed_before must prove unchanged state")
            if self.candidate_after_state_root is not None:
                raise ValueError("failed_before cannot carry candidate after evidence")
        elif self.terminal is FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT:
            if self.before_state_root != self.after_state_root:
                raise ValueError("failed_after evidence must retain committed prestate")
            if (
                self.admission_attempt is None
                or self.admission_attempt.terminal
                is not FinlandAdmissionAttemptTerminal.ADMITTED
            ):
                raise ValueError("failed_after requires the evaluated admission evidence")
            if (
                self.idempotence_account is not None
                and self.idempotence_account.terminal
                is not FinlandExactReplaceIdempotenceTerminal.REJECTED
            ):
                raise ValueError("failed idempotence account must be rejected")
        elif self.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE:
            if self.admission_attempt is not None:
                raise ValueError("unavailable cannot carry admission evidence")
            if self.before_state_root != self.after_state_root:
                raise ValueError("unavailable must prove unchanged state")
            if self.candidate_after_state_root is not None:
                raise ValueError("unavailable cannot carry candidate after evidence")
        else:
            raise ValueError(f"unhandled attempt terminal {self.terminal!r}")
        if (
            self.idempotence_account is not None
            and self.terminal
            not in {
                FinlandReplaceAttemptTerminal.NO_WRITE,
                FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            }
        ):
            raise ValueError("only no_write or failed_after may carry idempotence evidence")

        object.__setattr__(
            self,
            "attempt_root",
            leaf_hash(
                _ATTEMPT_DOMAIN,
                {
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.subject.transition_instant,
                    "attempt_order": self.attempt_order,
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "binding_root": self.binding.binding_root,
                    "admission_attempt_root": (
                        None
                        if self.admission_attempt is None
                        else self.admission_attempt.evidence_root
                    ),
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "candidate_after_state_root": self.candidate_after_state_root,
                    "idempotence_account_root": (
                        None
                        if self.idempotence_account is None
                        else self.idempotence_account.account_root
                    ),
                    "terminal": self.terminal.value,
                    "detail": self.detail,
                },
            ),
        )

    @property
    def admission_decision_root(self) -> str | None:
        """Expose detached decision evidence, never a gate carrier."""

        return (
            None
            if self.admission_attempt is None
            else self.admission_attempt.decision_root
        )

    @property
    def admission_reason_code(self) -> str | None:
        return None if self.admission_attempt is None else self.admission_attempt.reason_code

    @property
    def admission_required_proofs(self) -> tuple[str, ...]:
        return () if self.admission_attempt is None else self.admission_attempt.required_proofs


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
            else:
                if current.before_state_root != prior.before_state_root:
                    raise ValueError(
                        "sequential witness broken: failed transaction must leave "
                        "later prestate on the same commitment"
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
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    binding: FinlandExactPrestateBinding,
    mode: PhaseLocalAdmissionMode,
) -> FinlandPhaseLocalAdmissionDecision:
    """Phase-local validator for one exact-prestate-bound Replace attempt."""

    contradicted: list[str] = []
    unavailable: list[str] = []
    withheld: list[str] = []
    rejected: list[str] = []
    if type(subject) is not FinlandPlannedExactSectionReplaceSubject:
        raise TypeError("admission subject must be exactly typed")
    if binding.subject != subject:
        contradicted.append("planned_subject_binding_join")
    if subject.plan_member.replace_action_root != subject.construction.replace_action_root:
        contradicted.append("planned_action_join")
    if subject.payload_value_root != subject.construction.payload_value_root:
        contradicted.append("planned_payload_snapshot_join")
    if (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    ):
        withheld.append("exact_prestate_candidate_selected")
    elif (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
    ):
        unavailable.append("exact_prestate_candidate_selected")
    elif (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    ):
        rejected.append("exact_prestate_candidate_selected")
    elif (
        binding.terminal
        is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        or binding.selected_candidate is None
    ):
        contradicted.append("exact_prestate_candidate_selected")
    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        rejected.append("accepted_member_effect")
    intent = member.replace_intent
    if (
        type(intent) is not Replace
        or intent.kind is not IntentKind.REPLACE
        or type(intent.target) is not NodeTarget
        or member.payload is None
        or member.payload_value_root is None
        or member.replace_action_root is None
    ):
        unavailable.append("closed_replace_body")
    if binding.member_effect_root != member.effect_root:
        contradicted.append("member_effect_root_join")
    if binding.member_identity != member.member_identity:
        contradicted.append("member_identity_join")
    declared_target_path = tuple(subject.target.address.path)
    if binding.declared_target_path != declared_target_path:
        contradicted.append("declared_target_path")
    if (
        type(intent) is Replace
        and type(intent.target) is NodeTarget
        and intent.target.address != subject.compiled_occurrence.source.payload_binding_observation.operation_address
    ):
        contradicted.append("source_selector_join")
    if binding.selected_candidate is not None:
        if binding.selected_candidate.occupancy_class is not OccupancyClass.SUBSTANTIVE:
            rejected.append("substantive_occupancy")
        selected_path = binding.selected_candidate.resolved_path
        if selected_path is None:
            unavailable.append("declared_target_path")
        elif (
            selected_path != declared_target_path
            or selected_path != binding.declared_target_path
            or binding.selected_candidate.declared_target_path
            != declared_target_path
        ):
            contradicted.append("declared_target_path")
    if binding.prestate_snapshot_root == _ZERO_HASH:
        unavailable.append("exact_prestate_commitment")

    terminal: FinlandAdmissionAttemptTerminal | None = None
    required: list[str] = []
    if contradicted:
        terminal = FinlandAdmissionAttemptTerminal.CONTRADICTED
        required = contradicted + unavailable + withheld + rejected
    elif unavailable:
        terminal = FinlandAdmissionAttemptTerminal.UNAVAILABLE
        required = unavailable + withheld + rejected
    elif withheld:
        terminal = FinlandAdmissionAttemptTerminal.WITHHELD
        required = withheld + rejected
    elif rejected:
        terminal = FinlandAdmissionAttemptTerminal.REJECTED
        required = rejected
    if terminal is not None:
        return FinlandPhaseLocalAdmissionDecision(
            subject=subject,
            terminal=terminal,
            rule_id=FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID,
            reason_code=f"phase_local_admission_{terminal.value}",
            required_proofs=tuple(dict.fromkeys(required)),
            mode=mode,
        )
    return FinlandPhaseLocalAdmissionDecision(
        subject=subject,
        terminal=FinlandAdmissionAttemptTerminal.ADMITTED,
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
            "planned_subject_binding_join",
            "planned_action_join",
            "planned_payload_snapshot_join",
        ),
        mode=mode,
    )
