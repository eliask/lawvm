"""Finland-local exact whole-section Replace transaction.

Each direct-family member is handled by one private transaction: capture the
immutable immediate prestate, bind and independently check the complete exact
denominator, evaluate a stack-local gate, and call ``replace_at_witnessed``
once.  Attempt accounts retain only post-transaction evidence.  The module
returns the committed fold state to the direct selected-family consumer; its
outcome and attempt accounts are nonauthorizing evidence.  It does not mint a
permit, activate serving, or own effective-time history/PIT.
"""


from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, ClassVar, TypeGuard

from lawvm.core.ir import IRNode
from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.mutation_boundary import (
    MutationBoundaryReport,
    build_mutation_boundary_report,
)
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.tree_ops import WriteOutcome, replace_at_witnessed, resolve_required
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.compiled_exact_section_replace import CompiledExactSectionReplace
from lawvm.finland.compiled_exact_section_replace_verification import check_finland_compiled_replace_scope
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    FinlandPlannedExactSectionReplaceSubject,
    snapshot_native_mutation_path,
    bind_finland_exact_prestate,
)
from lawvm.finland.exact_node_replace_seal_adapter import (
    FinlandCheckedExactNodeReplacePostcondition,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandCheckedActualEnactedFixedDatePlan,
)
from lawvm.finland.actual_enacted_fixed_date_plan import Produced
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceIdempotenceAccount,
    FinlandExactReplaceIdempotenceProposition,
    FinlandExactReplaceIdempotenceTerminal,
)
from lawvm.core.apply_seam import PhaseLocalAdmissionMode
from lawvm.finland.phase_local_admission import (
    FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID,
    FinlandAdmissionAttemptAccount,
    FinlandAdmissionAttemptTerminal,
    FinlandReplaceAttemptAccount,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
    _admit_bound_attempt,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.e2_shadow_history import FinlandE2CaptureBuffer
    from lawvm.finland.structural_replace_transition_check import (
        FinlandCheckedStructuralReplaceTransitionPopulation,
    )

_OUTCOME_DOMAIN = "fi.structural_replace_transition_outcome.v4"
_POPULATION_DOMAIN = "fi.structural_replace_transition_population.v3"
_RECEIPT_DOMAIN = "fi.structural_replace_transition_receipt.v2"
_AUDIT_DOMAIN = "fi.structural_replace_transition_audit.v1"
_BOUNDARY_DOMAIN = "fi.structural_replace_transition_boundary.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)
_WITNESS_HELPER = "finland.structural_replace_transition.replace_at_witnessed"

FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID = (
    "fi.structural_replace_transition.exact_whole_section.v2"
)


def _require_subject(
    value: object,
    field_name: str = "subject",
) -> FinlandPlannedExactSectionReplaceSubject:
    if type(value) is not FinlandPlannedExactSectionReplaceSubject:
        raise TypeError(f"{field_name} must be exactly FinlandPlannedExactSectionReplaceSubject")
    return value


class FinlandStructuralReplaceAdmissionError(ValueError):
    """Loud pre-attempt refusal for a malformed checked boundary relation."""

    diagnostic_code = "FI_STRUCTURAL_REPLACE_ADMISSION_ERROR"

    def __init__(self, *, code: str, field_path: str, repair: str) -> None:
        for name, value in (
            ("code", code),
            ("field_path", field_path),
            ("repair", repair),
        ):
            if type(value) is not str or not value.strip():
                raise TypeError(f"{name} must be non-empty text")
        self.code = code
        self.field_path = field_path
        self.repair = repair
        super().__init__(
            f"{self.diagnostic_code}: {code} at {field_path}; {repair}"
        )


class FinlandStructuralReplaceRollbackDisposition(Enum):
    """Closed write-ledger disposition for a negative private computation."""

    ROLLED_BACK_NO_COMMITTED_OUTPUTS = "rolled_back_no_committed_outputs"


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceFailureEvidence:
    """Typed rollback evidence for an unsuccessful private transaction."""

    subject: FinlandPlannedExactSectionReplaceSubject
    transition_instant: str
    failure_stage: str
    before_snapshot: ImmutableIRStateSnapshot | None
    returned_snapshot: ImmutableIRStateSnapshot | None
    candidate_snapshot: ImmutableIRStateSnapshot | None
    receipt: WriteReceipt | None
    audit: ObservedWriteAudit | None
    boundary: MutationBoundaryReport | None
    rollback_root: str | None
    rollback_disposition: FinlandStructuralReplaceRollbackDisposition
    committed_receipt_count: int
    committed_consequence_count: int
    successor_count: int
    detail: str
    evidence_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_subject(self.subject)
        if self.transition_instant != self.subject.transition_instant:
            raise ValueError("failure evidence instant does not join subject")
        if type(self.failure_stage) is not str or not self.failure_stage.strip():
            raise ValueError("failure evidence stage must be non-empty text")
        if self.before_snapshot is not None:
            if type(self.before_snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError("failure evidence before snapshot must be immutable")
            if self.before_snapshot.snapshot_root != self.before_snapshot.recompute_root():
                raise ValueError("failure evidence before snapshot is not reproducible")
        for name, snapshot in (
            ("returned_snapshot", self.returned_snapshot),
            ("candidate_snapshot", self.candidate_snapshot),
        ):
            if snapshot is not None:
                if type(snapshot) is not ImmutableIRStateSnapshot:
                    raise TypeError(f"failure evidence {name} must be immutable")
                if snapshot.snapshot_root != snapshot.recompute_root():
                    raise ValueError(f"failure evidence {name} is not reproducible")
        for name, body, expected in (
            ("receipt", self.receipt, WriteReceipt),
            ("audit", self.audit, ObservedWriteAudit),
            ("boundary", self.boundary, MutationBoundaryReport),
        ):
            if body is not None and type(body) is not expected:
                raise TypeError(f"failure evidence {name} is not {expected.__name__}")
        if self.rollback_root is not None:
            _require_hash(self.rollback_root, "rollback_root")
        if (
            type(self.rollback_disposition)
            is not FinlandStructuralReplaceRollbackDisposition
        ):
            raise TypeError("failure rollback disposition must be exactly typed")
        if self.before_snapshot is None:
            if self.returned_snapshot is not None or self.rollback_root is not None:
                raise ValueError(
                    "failure without a captured prestate cannot claim rollback equality"
                )
        else:
            if self.returned_snapshot is None:
                raise ValueError("captured failure prestate requires returned snapshot")
            if (
                self.returned_snapshot.snapshot_root
                != self.before_snapshot.snapshot_root
                or self.rollback_root != self.before_snapshot.snapshot_root
            ):
                raise ValueError("failure rollback does not preserve the exact prestate")
        for name, value in (
            ("committed_receipt_count", self.committed_receipt_count),
            ("committed_consequence_count", self.committed_consequence_count),
            ("successor_count", self.successor_count),
        ):
            if type(value) is not int or value < 0:
                raise TypeError(f"failure evidence {name} must be non-negative int")
        if (self.committed_receipt_count, self.committed_consequence_count, self.successor_count) != (0, 0, 0):
            raise ValueError("failure evidence must prove zero committed consequences")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("failure evidence detail must be bounded text")
        object.__setattr__(
            self,
            "evidence_root",
            leaf_hash(
                "fi.structural_replace_transition_failure.v1",
                {
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.transition_instant,
                    "failure_stage": self.failure_stage,
                    "before_snapshot_root": (
                        None
                        if self.before_snapshot is None
                        else self.before_snapshot.snapshot_root
                    ),
                    "returned_snapshot_root": None if self.returned_snapshot is None else self.returned_snapshot.snapshot_root,
                    "candidate_snapshot_root": None if self.candidate_snapshot is None else self.candidate_snapshot.snapshot_root,
                    "receipt_root": None if self.receipt is None else structural_replace_receipt_root(self.receipt),
                    "audit_root": None if self.audit is None else structural_replace_audit_root(self.audit),
                    "boundary_root": None if self.boundary is None else structural_replace_boundary_root(self.boundary),
                    "rollback_root": self.rollback_root,
                    "rollback_disposition": self.rollback_disposition.value,
                    "committed_receipt_count": self.committed_receipt_count,
                    "committed_consequence_count": self.committed_consequence_count,
                    "successor_count": self.successor_count,
                    "detail": self.detail,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class RequiredReplaceEffectUnresolved:
    """Non-authorizing influence retained for every negative result."""

    subject: FinlandPlannedExactSectionReplaceSubject
    transition_instant: str
    outcome_root: str
    attempt_root: str
    binding_root: str
    reason_codes: tuple[str, ...]
    dependency_paths: tuple[str, ...]
    check_root: str | None = None
    unresolved_root: str = field(init=False)

    @property
    def subject_root(self) -> str:
        return self.subject.subject_root

    def __post_init__(self) -> None:
        _require_subject(self.subject)
        for name, value in (
            ("outcome_root", self.outcome_root),
            ("attempt_root", self.attempt_root),
            ("binding_root", self.binding_root),
        ):
            _require_hash(value, name)
        if type(self.transition_instant) is not str or not self.transition_instant.strip():
            raise ValueError("transition_instant must be non-empty canonical text")
        if self.transition_instant != self.subject.transition_instant:
            raise ValueError("required effect instant does not join subject")
        if type(self.reason_codes) is not tuple or not self.reason_codes:
            raise ValueError("required effect unresolved requires reasons")
        if any(type(code) is not str or not code.strip() for code in self.reason_codes):
            raise TypeError("required effect unresolved reason codes must be text")
        if type(self.dependency_paths) is not tuple:
            raise TypeError("required effect unresolved dependencies must be tuple")
        if any(type(path) is not str or not path.strip() for path in self.dependency_paths):
            raise TypeError("required effect unresolved dependency paths must be text")
        if self.check_root is not None:
            _require_hash(self.check_root, "check_root")
        object.__setattr__(
            self,
            "unresolved_root",
            leaf_hash(
                "fi.required_replace_effect_unresolved.v1",
                {
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.transition_instant,
                    "outcome_root": self.outcome_root,
                    "attempt_root": self.attempt_root,
                    "binding_root": self.binding_root,
                    "reason_codes": list(self.reason_codes),
                    "dependency_paths": list(self.dependency_paths),
                    "check_root": self.check_root,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class _StructuralReplaceTransitionResult:
    """Common evidence carried by each closed nominal terminal."""

    outcome: FinlandStructuralReplaceTransitionOutcome
    unresolved: RequiredReplaceEffectUnresolved | None
    reason_codes: tuple[str, ...]
    result_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.outcome) is not FinlandStructuralReplaceTransitionOutcome:
            raise TypeError("transition result requires one typed outcome")
        if type(self.reason_codes) is not tuple:
            raise TypeError("transition result reason codes must be tuple")
        if any(type(code) is not str or not code.strip() for code in self.reason_codes):
            raise TypeError("transition result reason codes must be non-empty text")
        if self.unresolved is not None and type(self.unresolved) is not RequiredReplaceEffectUnresolved:
            raise TypeError("transition result unresolved evidence must be exactly typed")
        positive = type(self) in {TransitionApplied, TransitionBenignNoWrite}
        if positive:
            if self.unresolved is not None:
                raise ValueError("positive transition cannot retain unresolved effect")
            if self.reason_codes:
                raise ValueError("positive transition cannot retain blocking reasons")
        else:
            if self.unresolved is None or not self.reason_codes:
                raise ValueError(
                    "negative transition requires unresolved effect and reasons"
                )
            if self.unresolved.reason_codes != self.reason_codes:
                raise ValueError("transition reasons do not join unresolved effect")
        outcome = self.outcome
        if type(self) is TransitionApplied:
            if (
                outcome.before_state_root == outcome.after_state_root
                or outcome.receipt_root is None
                or outcome.audit_root is None
                or outcome.boundary_root is None
                or outcome.resolved_target_path is None
                or outcome.idempotence_account is not None
                or outcome.candidate_after_state_root is not None
                or outcome.admission_decision_root is None
                or outcome.exact_node_replace_postcondition_root is None
                or outcome.audit_status not in {"clean", "qualified"}
                or outcome.unexplained_boundary_path_count != 0
            ):
                raise ValueError("applied transition lacks changed checked consequence")
        elif type(self) is TransitionBenignNoWrite:
            if (
                outcome.before_state_root != outcome.after_state_root
                or outcome.receipt_root is None
                or outcome.audit_root is None
                or outcome.boundary_root is None
                or outcome.resolved_target_path is None
                or outcome.idempotence_account is None
                or outcome.idempotence_account.terminal
                is not FinlandExactReplaceIdempotenceTerminal.PROVED
                or outcome.candidate_after_state_root is not None
                or outcome.admission_decision_root is None
                or outcome.exact_node_replace_postcondition_root is None
                or outcome.audit_status not in {"clean", "qualified"}
                or outcome.unexplained_boundary_path_count != 0
            ):
                raise ValueError("benign transition lacks complete no-write proof")
        else:
            if (
                outcome.before_state_root != outcome.after_state_root
                or outcome.exact_node_replace_postcondition_root is not None
            ):
                raise ValueError("negative transition must retain the private prestate")
        object.__setattr__(
            self,
            "result_root",
            leaf_hash(
                "fi.structural_replace_transition_result.v1",
                {
                    "species": type(self).__name__,
                    "outcome_root": self.outcome.outcome_root,
                    "unresolved_root": None if self.unresolved is None else self.unresolved.unresolved_root,
                    "reason_codes": list(self.reason_codes),
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class TransitionApplied(_StructuralReplaceTransitionResult):
    pass


@dataclass(frozen=True, slots=True)
class TransitionBenignNoWrite(_StructuralReplaceTransitionResult):
    pass


@dataclass(frozen=True, slots=True)
class TransitionRejected(_StructuralReplaceTransitionResult):
    pass


@dataclass(frozen=True, slots=True)
class TransitionWithheld(_StructuralReplaceTransitionResult):
    pass


@dataclass(frozen=True, slots=True)
class TransitionUnavailable(_StructuralReplaceTransitionResult):
    pass


@dataclass(frozen=True, slots=True)
class TransitionContradicted(_StructuralReplaceTransitionResult):
    pass


FinlandStructuralReplaceTransitionResult = (
    TransitionApplied
    | TransitionBenignNoWrite
    | TransitionRejected
    | TransitionWithheld
    | TransitionUnavailable
    | TransitionContradicted
)


def _is_transition_result(
    value: _StructuralReplaceTransitionResult,
) -> TypeGuard[FinlandStructuralReplaceTransitionResult]:
    """Narrow only after exact closed-species admission."""

    return type(value) in {
        TransitionApplied,
        TransitionBenignNoWrite,
        TransitionRejected,
        TransitionWithheld,
        TransitionUnavailable,
        TransitionContradicted,
    }


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionComputation:
    """One plan-bound private computation and all of its evidence."""

    subject: FinlandPlannedExactSectionReplaceSubject
    result: FinlandStructuralReplaceTransitionResult
    attempt: FinlandReplaceAttemptAccount
    before_snapshot: ImmutableIRStateSnapshot | None
    returned_snapshot: ImmutableIRStateSnapshot | None
    live_witness: FinlandStructuralReplaceTransitionLiveWitness | None
    failure_evidence: FinlandStructuralReplaceFailureEvidence | None
    computation_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_subject(self.subject)
        if not isinstance(
            self.result,
            (
                TransitionApplied,
                TransitionBenignNoWrite,
                TransitionRejected,
                TransitionWithheld,
                TransitionUnavailable,
                TransitionContradicted,
            ),
        ):
            raise TypeError("computation result is outside the closed transition union")
        if type(self.attempt) is not FinlandReplaceAttemptAccount:
            raise TypeError("computation attempt must be exactly typed")
        if self.before_snapshot is not None and type(self.before_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("computation before snapshot must be immutable")
        if self.returned_snapshot is not None and type(self.returned_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("computation returned snapshot must be immutable")
        if self.live_witness is not None and type(self.live_witness) is not FinlandStructuralReplaceTransitionLiveWitness:
            raise TypeError("computation live witness must be exactly typed")
        if self.failure_evidence is not None and type(self.failure_evidence) is not FinlandStructuralReplaceFailureEvidence:
            raise TypeError("computation failure evidence must be exactly typed")
        if self.result.outcome.attempt_root != self.attempt.attempt_root:
            raise ValueError("computation result does not join attempt")
        if self.attempt.subject != self.subject:
            raise ValueError("computation attempt does not join planned subject")
        if self.result.outcome.subject != self.subject:
            raise ValueError("computation outcome does not join planned subject")
        if self.result.outcome.before_state_root != self.attempt.before_state_root:
            raise ValueError("computation result does not join attempt prestate")
        subject_root = self.subject.subject_root
        transition_instant = self.subject.transition_instant
        _require_hash(subject_root, "planned subject_root")
        if type(transition_instant) is not str or not transition_instant.strip():
            raise TypeError("planned subject transition_instant must be non-empty text")
        if self.result.unresolved is not None:
            if (
                self.result.unresolved.subject != self.subject
                or self.result.unresolved.subject_root != subject_root
            ):
                raise ValueError("unresolved effect does not join subject")
            if self.result.unresolved.transition_instant != transition_instant:
                raise ValueError("unresolved effect does not join instant")
            if self.result.unresolved.outcome_root != self.result.outcome.outcome_root:
                raise ValueError("unresolved effect does not join outcome")
        positive = type(self.result) in {TransitionApplied, TransitionBenignNoWrite}
        if positive:
            if (
                self.live_witness is None
                or self.failure_evidence is not None
                or self.before_snapshot is None
                or self.returned_snapshot is None
            ):
                raise ValueError(
                    "positive computation requires complete live bodies only"
                )
            if self.live_witness.subject != self.subject:
                raise ValueError("positive witness does not join subject")
            if (
                self.before_snapshot.snapshot_root
                != self.result.outcome.before_state_root
                or self.returned_snapshot.snapshot_root
                != self.result.outcome.after_state_root
            ):
                raise ValueError("positive snapshots do not join outcome")
        else:
            if self.live_witness is not None or self.failure_evidence is None:
                raise ValueError(
                    "negative computation requires failure evidence and no live witness"
                )
            if self.failure_evidence.before_snapshot != self.before_snapshot:
                raise ValueError("failure evidence does not join computation prestate")
            if (
                self.failure_evidence.subject != self.subject
                or self.failure_evidence.transition_instant != transition_instant
            ):
                raise ValueError("failure evidence does not join computation subject")
        object.__setattr__(
            self,
            "computation_root",
            leaf_hash(
                "fi.structural_replace_transition_computation.v1",
                {
                    "subject_root": subject_root,
                    "result_root": self.result.result_root,
                    "attempt_root": self.attempt.attempt_root,
                    "before_snapshot_root": None if self.before_snapshot is None else self.before_snapshot.snapshot_root,
                    "returned_snapshot_root": None if self.returned_snapshot is None else self.returned_snapshot.snapshot_root,
                    "live_witness": None if self.live_witness is None else self.live_witness.attempt_order,
                    "failure_evidence_root": None if self.failure_evidence is None else self.failure_evidence.evidence_root,
                },
            ),
        )

@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionContext:
    """Process-private trusted start context for one sealed transition wave.

    This carrier is captured from the live ``ReplayState`` immediately before
    sealing and is never a permit, a durable history fact, or source/member
    evidence.  Consumers must receive the same instance's values rather than
    deriving a starting revision from detached transition rows.
    """

    before_state_root: str
    initial_state_revision: int
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan
    scope_base: IRNode | None = field(default=None, repr=False, compare=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.before_state_root, "before_state_root")
        if type(self.initial_state_revision) is not int or self.initial_state_revision < 0:
            raise TypeError("initial_state_revision must be a non-negative int")
        if self.scope_base is not None and type(self.scope_base) is not IRNode:
            raise TypeError("transition scope base must be exactly IRNode")
        from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
            FinlandCheckedActualEnactedFixedDatePlan,
        )

        if type(self.checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
            raise TypeError(
                "checked_plan must be exactly FinlandCheckedActualEnactedFixedDatePlan"
            )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionLiveWitness:
    """Ephemeral live bodies captured at one witnessed write boundary.

    This carrier is phase-local evidence only.  It is deliberately absent
    from every population root and is never serialized, retained as a permit,
    or consulted as mutation authority.
    """

    attempt_order: int
    attempt: FinlandReplaceAttemptAccount
    subject: FinlandPlannedExactSectionReplaceSubject
    transition_instant: str
    member_identity: str
    member_effect_root: str
    operation_identity: str
    transaction_identity: str
    selected_candidate_root: str
    canonical_legal_path: tuple[tuple[str, str], ...]
    native_mutation_path: tuple[tuple[str, str], ...]
    before_snapshot: ImmutableIRStateSnapshot
    after_snapshot: ImmutableIRStateSnapshot
    receipt: WriteReceipt
    audit: ObservedWriteAudit
    boundary: MutationBoundaryReport
    exact_node_replace_postcondition: FinlandCheckedExactNodeReplacePostcondition

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("live witness attempt_order must be non-negative")
        if type(self.attempt) is not FinlandReplaceAttemptAccount:
            raise TypeError("live witness attempt must be exactly FinlandReplaceAttemptAccount")
        _require_subject(self.subject)
        subject_root = self.subject.subject_root
        subject_instant = self.subject.transition_instant
        _require_hash(subject_root, "live witness subject_root")
        if subject_instant != self.transition_instant:
            raise ValueError("live witness instant does not join subject")
        if type(self.transition_instant) is not str or not self.transition_instant.strip():
            raise ValueError("live witness transition instant must be non-empty text")
        if self.attempt.attempt_order != self.attempt_order:
            raise ValueError("live witness attempt does not join order")
        if self.attempt.member_identity != self.member_identity:
            raise ValueError("live witness attempt does not join member")
        if self.attempt.member_effect_root != self.member_effect_root:
            raise ValueError("live witness attempt does not join member effect")
        if self.attempt.binding.operation_identity != self.operation_identity:
            raise ValueError("live witness attempt does not join operation")
        if self.attempt.binding.transaction_identity != self.transaction_identity:
            raise ValueError("live witness attempt does not join transaction")
        selected = self.attempt.binding.selected_candidate
        declared_target = tuple(self.subject.target.address.path)
        if (
            selected is None
            or selected.candidate_root != self.selected_candidate_root
            or selected.resolved_path != declared_target
            or selected.declared_target_path != declared_target
            or self.attempt.binding.declared_target_path != declared_target
            or self.canonical_legal_path != declared_target
        ):
            raise ValueError(
                "live witness selected canonical address does not join declared target"
            )
        for field_name, value in (
            ("member_identity", self.member_identity),
            ("member_effect_root", self.member_effect_root),
            ("operation_identity", self.operation_identity),
            ("transaction_identity", self.transaction_identity),
            ("selected_candidate_root", self.selected_candidate_root),
        ):
            _require_hash(value, field_name)
        for field_name, path in (
            ("canonical_legal_path", self.canonical_legal_path),
            ("native_mutation_path", self.native_mutation_path),
        ):
            if type(path) is not tuple or not path:
                raise ValueError(f"{field_name} must be a non-empty path")
            for index, step in enumerate(path):
                if (
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or type(step[1]) is not str
                    or not step[0].strip()
                    or step[0] != step[0].strip()
                    or step[1] != step[1].strip()
                ):
                    raise ValueError(f"{field_name}[{index}] must be canonical text")
        for field_name, snapshot in (
            ("before_snapshot", self.before_snapshot),
            ("after_snapshot", self.after_snapshot),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(f"{field_name} must be exactly ImmutableIRStateSnapshot")
            if snapshot.snapshot_root != snapshot.recompute_root():
                raise ValueError(f"{field_name} root does not recompute")
        for field_name, body, expected_type in (
            ("receipt", self.receipt, WriteReceipt),
            ("audit", self.audit, ObservedWriteAudit),
            ("boundary", self.boundary, MutationBoundaryReport),
        ):
            if type(body) is not expected_type:
                raise TypeError(f"{field_name} must be exactly {expected_type.__name__}")
        if (
            type(self.exact_node_replace_postcondition)
            is not FinlandCheckedExactNodeReplacePostcondition
        ):
            raise TypeError(
                "live witness exact-node postcondition must be exactly typed"
            )
        if self.receipt.op_id != self.member_identity:
            raise ValueError("live witness receipt does not join member")
        if self.receipt.helper != _WITNESS_HELPER:
            raise ValueError("live witness receipt names a different write helper")
        if self.receipt.action != "replace":
            raise ValueError("live witness receipt does not name Replace")
        if self.receipt.bound_target_path != self.native_mutation_path:
            raise ValueError("live witness receipt does not join native target")
        landed = self.receipt.landed_primary_path
        native = self.native_mutation_path
        if landed != native and (landed is None or landed[: len(native)] != native):
            raise ValueError("live witness landed path does not join native target")
        if self.audit.op_id != self.receipt.op_id:
            raise ValueError("live witness audit does not join receipt")
        if self.boundary.unexplained_changed_paths:
            raise ValueError("live witness boundary retains unexplained paths")
        if self.authorizes_mutation or self.replay_authorized or self.grants_execution_permit:
            raise ValueError("live witness must remain nonauthorizing")


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionLiveWitnessPopulation:
    """Source-order transient live witnesses, excluded from population roots."""

    member_effect_population_root: str
    affected_work_id: str
    witnesses: tuple[FinlandStructuralReplaceTransitionLiveWitness, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.member_effect_population_root, "member_effect_population_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.witnesses) is not tuple:
            raise TypeError("live witnesses must be exactly tuple")
        if any(
            type(witness) is not FinlandStructuralReplaceTransitionLiveWitness
            for witness in self.witnesses
        ):
            raise TypeError("live witnesses must be exactly typed")
        orders = tuple(witness.attempt_order for witness in self.witnesses)
        if orders != tuple(sorted(orders)) or len(set(orders)) != len(orders):
            raise ValueError("live witnesses must remain in strict source order")
        if self.authorizes_mutation or self.replay_authorized or self.grants_execution_permit:
            raise ValueError("live witness population must remain nonauthorizing")


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionSealResult:
    """Typed return-owned result for transition population sealing."""

    population: FinlandStructuralReplaceTransitionPopulation
    checked_population: "FinlandCheckedStructuralReplaceTransitionPopulation"
    attempt_population: FinlandReplaceAttemptPopulation
    fold_state: IRNode | None
    live_witnesses: FinlandStructuralReplaceTransitionLiveWitnessPopulation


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


def _paths_json(paths: tuple[tuple[tuple[str, str], ...], ...]) -> list[list[list[str]]]:
    return [list(list(step) for step in path) for path in paths]


def structural_replace_receipt_root(receipt: WriteReceipt) -> str:
    """Commit detached WriteReceipt discriminators for one sealed outcome."""

    if type(receipt) is not WriteReceipt:
        raise TypeError("receipt must be exactly WriteReceipt")
    return leaf_hash(
        _RECEIPT_DOMAIN,
        {
            "op_id": receipt.op_id,
            "helper": receipt.helper,
            "action": receipt.action,
            "bound_target_path": _path_json(receipt.bound_target_path),
            "landed_primary_path": _path_json(receipt.landed_primary_path),
            "created_paths": _paths_json(receipt.created_paths),
            "replaced_paths": _paths_json(receipt.replaced_paths),
            "removed_paths": _paths_json(receipt.removed_paths),
            "consumed_paths": _paths_json(receipt.consumed_paths),
            "renumbered_paths": [
                [_path_json(from_path), _path_json(to_path)]
                for from_path, to_path in receipt.renumbered_paths
            ],
            "placeholder_created_paths": _paths_json(receipt.placeholder_created_paths),
            "placeholder_consumed_paths": _paths_json(receipt.placeholder_consumed_paths),
            "pre_hashes": {
                key: receipt.pre_hashes[key] for key in sorted(receipt.pre_hashes)
            },
            "post_hashes": {
                key: receipt.post_hashes[key] for key in sorted(receipt.post_hashes)
            },
            "recovery_rule_ids": list(receipt.recovery_rule_ids),
            "migration_rule_ids": list(receipt.migration_rule_ids),
            "fallback_rule_ids": list(receipt.fallback_rule_ids),
            "divergence_kind": (
                None if receipt.divergence_kind is None else receipt.divergence_kind.value
            ),
            "source_anchor": (
                None
                if receipt.source_anchor is None
                else {
                    "source_artifact_id": receipt.source_anchor.source_artifact_id,
                    "byte_offset": receipt.source_anchor.byte_offset,
                    "byte_len": receipt.source_anchor.byte_len,
                    "quote_hash": receipt.source_anchor.quote_hash,
                }
            ),
        },
    )


def structural_replace_audit_root(audit: ObservedWriteAudit) -> str:
    """Commit detached ObservedWriteAudit discriminators for one sealed outcome."""

    if type(audit) is not ObservedWriteAudit:
        raise TypeError("audit must be exactly ObservedWriteAudit")
    return leaf_hash(
        _AUDIT_DOMAIN,
        {
            "op_id": audit.op_id,
            "audit_status": audit.audit_status,
            "observed_changed_paths": _paths_json(audit.observed_changed_paths),
            "receipt_declared_paths": _paths_json(audit.receipt_declared_paths),
            "undeclared_paths": _paths_json(audit.undeclared_paths),
            "unobserved_declared_paths": _paths_json(audit.unobserved_declared_paths),
            "matched_rule_ids": list(audit.matched_rule_ids),
        },
    )


def structural_replace_boundary_root(report: MutationBoundaryReport) -> str:
    """Commit detached mutation-boundary facts for one sealed outcome."""

    if type(report) is not MutationBoundaryReport:
        raise TypeError("report must be exactly MutationBoundaryReport")
    return leaf_hash(
        _BOUNDARY_DOMAIN,
        {
            "changed_paths": _paths_json(report.changed_paths),
            "allowed_prefixes": _paths_json(report.allowed_prefixes),
            "covered_changed_paths": _paths_json(report.covered_changed_paths),
            "unexplained_changed_paths": _paths_json(report.unexplained_changed_paths),
        },
    )


def _detached_write_evidence_contradiction(
    *,
    receipt: WriteReceipt,
    audit: ObservedWriteAudit,
    member_identity: str,
    native_path: tuple[tuple[str, str], ...],
) -> str | None:
    """Classify contradictions visible without a usable returned tree."""

    if type(receipt) is not WriteReceipt:
        raise TypeError("witnessed write returned a malformed receipt body")
    if type(audit) is not ObservedWriteAudit:
        raise TypeError("witnessed write returned a malformed audit body")
    contradictions: list[str] = []
    if receipt.op_id != member_identity:
        contradictions.append("receipt operation identity")
    if audit.op_id != receipt.op_id:
        contradictions.append("receipt/audit operation identity")
    if receipt.helper != _WITNESS_HELPER:
        contradictions.append("receipt helper")
    if receipt.action != "replace":
        contradictions.append("receipt action")
    if receipt.bound_target_path != native_path:
        contradictions.append("receipt bound target")
    expected_landed = (
        audit.observed_changed_paths[0]
        if audit.observed_changed_paths
        else native_path
    )
    if receipt.landed_primary_path != expected_landed:
        contradictions.append("receipt landed target")
    if any(
        (
            receipt.created_paths,
            receipt.removed_paths,
            receipt.consumed_paths,
            receipt.renumbered_paths,
            receipt.placeholder_created_paths,
            receipt.placeholder_consumed_paths,
        )
    ):
        contradictions.append("receipt non-Replace footprint category")
    if receipt.replaced_paths != audit.observed_changed_paths:
        contradictions.append("receipt Replace footprint")
    if audit.receipt_declared_paths != receipt.declared_footprint():
        contradictions.append("audit declared footprint")
    if any(path[: len(native_path)] != native_path for path in audit.observed_changed_paths):
        contradictions.append("audit changed path outside bound target")
    if (
        audit.audit_status != "clean"
        or audit.undeclared_paths
        or audit.unobserved_declared_paths
        or audit.matched_rule_ids
    ):
        contradictions.append("audit status or unexplained footprint")
    if receipt.named_rule_ids() or receipt.source_anchor is not None:
        contradictions.append("receipt foreign rule or source claim")
    if receipt.divergence_kind is not None:
        contradictions.append("receipt unexpected divergence classification")
    expected_hash_keys = tuple(
        sorted(receipt_address_string(path) for path in receipt.declared_footprint())
    )
    if tuple(sorted(receipt.pre_hashes)) != expected_hash_keys:
        contradictions.append("receipt pre-hash coverage")
    if tuple(sorted(receipt.post_hashes)) != expected_hash_keys:
        contradictions.append("receipt post-hash coverage")
    if not contradictions:
        return None
    return "; ".join(contradictions)[:400]


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionOutcome:
    """Sealed structural Replace transition outcome value + account facts."""

    attempt_order: int
    subject: FinlandPlannedExactSectionReplaceSubject
    transition_instant: str
    label: str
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
    before_node_count: int | None
    after_node_count: int | None
    state_revision: int
    receipt_root: str | None
    audit_root: str | None
    audit_status: str | None
    boundary_root: str | None
    unexplained_boundary_path_count: int
    detail: str
    exact_node_replace_postcondition_root: str | None = None
    candidate_after_state_root: str | None = None
    idempotence_account: FinlandExactReplaceIdempotenceAccount | None = None
    outcome_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
        _require_subject(self.subject, "outcome subject")
        if self.transition_instant != self.subject.transition_instant:
            raise ValueError("outcome transition instant does not join subject")
        if type(self.label) is not str or not self.label:
            raise ValueError("outcome label must be non-empty text")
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
        if self.candidate_after_state_root is not None:
            _require_hash(self.candidate_after_state_root, "candidate_after_state_root")
        if self.attempt_order != self.subject.plan_member.source_member_order:
            raise ValueError("outcome order does not join planned subject")
        if self.label != self.subject.target.address.path[-1][1]:
            raise ValueError("outcome label does not join planned subject")
        if self.declared_target_path != self.subject.target.address.path:
            raise ValueError("outcome target does not join planned subject")
        if (
            self.resolved_target_path is not None
            and self.resolved_target_path != self.declared_target_path
        ):
            raise ValueError(
                "outcome resolved canonical address does not equal declared target"
            )
        if (
            self.idempotence_account is not None
            and type(self.idempotence_account) is not FinlandExactReplaceIdempotenceAccount
        ):
            raise TypeError("idempotence_account must be exactly typed")
        if self.idempotence_account is not None:
            account = self.idempotence_account
            if account.member_identity != self.member_identity:
                raise ValueError("idempotence account does not join outcome member")
            if account.member_effect_root != self.member_effect_root:
                raise ValueError("idempotence account does not join outcome effect")
            if account.operation_identity != self.operation_identity:
                raise ValueError("idempotence account does not join outcome operation")
            if account.admission_decision_root != self.admission_decision_root:
                raise ValueError("idempotence account does not join outcome admission decision")
            if account.committed_prestate_root != self.before_state_root:
                raise ValueError("idempotence account does not join outcome prestate")
            if account.observed_after_state_root != self.after_state_root:
                if self.candidate_after_state_root != account.observed_after_state_root:
                    raise ValueError("idempotence account does not join outcome after-state")
            if self.resolved_target_path is None:
                raise ValueError("idempotence account requires a resolved target path")
            if account.selected_target_path != self.resolved_target_path:
                raise ValueError("idempotence account does not join outcome target path")
            if account.receipt_root != self.receipt_root:
                raise ValueError("idempotence account does not join outcome receipt")
            if account.audit_root != self.audit_root:
                raise ValueError("idempotence account does not join outcome audit")
            if account.boundary_root != self.boundary_root:
                raise ValueError("idempotence account does not join outcome boundary")
            if account.audit_status != self.audit_status:
                raise ValueError("idempotence account does not join outcome audit status")
            if account.unexplained_boundary_path_count != self.unexplained_boundary_path_count:
                raise ValueError("idempotence account does not join outcome boundary count")
        if self.before_node_count is not None and (
            type(self.before_node_count) is not int or self.before_node_count < 1
        ):
            raise TypeError("before_node_count must be a positive int when present")
        if self.after_node_count is not None and (
            type(self.after_node_count) is not int or self.after_node_count < 1
        ):
            raise TypeError("after_node_count must be a positive int when present")
        if type(self.state_revision) is not int or self.state_revision < 0:
            raise TypeError("state_revision must be a non-negative int")
        if self.receipt_root is not None:
            _require_hash(self.receipt_root, "receipt_root")
        if self.audit_root is not None:
            _require_hash(self.audit_root, "audit_root")
        if self.boundary_root is not None:
            _require_hash(self.boundary_root, "boundary_root")
        if self.exact_node_replace_postcondition_root is not None:
            _require_hash(
                self.exact_node_replace_postcondition_root,
                "exact_node_replace_postcondition_root",
            )
        if self.audit_status is not None and self.audit_status not in {
            "clean",
            "qualified",
            "violation",
        }:
            raise ValueError("audit_status must be clean|qualified|violation when present")
        if type(self.unexplained_boundary_path_count) is not int or (
            self.unexplained_boundary_path_count < 0
        ):
            raise TypeError("unexplained_boundary_path_count must be a non-negative int")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("outcome detail must be non-empty text of at most 400 characters")
        object.__setattr__(
            self,
            "outcome_root",
            leaf_hash(
                _OUTCOME_DOMAIN,
                {
                    "attempt_order": self.attempt_order,
                    "subject_root": self.subject.subject_root,
                    "transition_instant": self.transition_instant,
                    "label": self.label,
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
                    "candidate_after_state_root": self.candidate_after_state_root,
                    "idempotence_account_root": (
                        None
                        if self.idempotence_account is None
                        else self.idempotence_account.account_root
                    ),
                    "before_node_count": self.before_node_count,
                    "after_node_count": self.after_node_count,
                    "state_revision": self.state_revision,
                    "receipt_root": self.receipt_root,
                    "audit_root": self.audit_root,
                    "audit_status": self.audit_status,
                    "boundary_root": self.boundary_root,
                    "exact_node_replace_postcondition_root": (
                        self.exact_node_replace_postcondition_root
                    ),
                    "unexplained_boundary_path_count": self.unexplained_boundary_path_count,
                    "detail": self.detail,
                    "rule_id": FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionPopulation:
    """Ordered complete computations for one checked exact-Replace plan."""

    member_effect_population_root: str
    attempt_population_root: str
    affected_work_id: str
    computations: tuple[FinlandStructuralReplaceTransitionComputation, ...]
    coverage_total: int
    coverage_applied_or_no_write: int
    coverage_residual: int
    population_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    @property
    def outcomes(self) -> tuple[FinlandStructuralReplaceTransitionOutcome, ...]:
        """Detached outcome accounts in exact checked-plan order."""

        return tuple(computation.result.outcome for computation in self.computations)

    def __post_init__(self) -> None:
        _require_hash(
            self.member_effect_population_root,
            "member_effect_population_root",
        )
        _require_hash(self.attempt_population_root, "attempt_population_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.computations) is not tuple or not self.computations:
            raise ValueError("transition population requires at least one computation")
        if any(
            type(computation) is not FinlandStructuralReplaceTransitionComputation
            for computation in self.computations
        ):
            raise TypeError(
                "computations must be FinlandStructuralReplaceTransitionComputation"
            )
        outcomes = self.outcomes
        orders = tuple(outcome.attempt_order for outcome in outcomes)
        if orders != tuple(range(len(outcomes))):
            raise ValueError("computations must be contiguous checked-plan order")
        if self.coverage_total != len(self.computations):
            raise ValueError("coverage_total must equal computation count")
        applied = sum(
            1
            for computation in self.computations
            if type(computation.result) in {TransitionApplied, TransitionBenignNoWrite}
        )
        if applied != self.coverage_applied_or_no_write:
            raise ValueError("coverage_applied_or_no_write must match positive terminals")
        if self.coverage_applied_or_no_write + self.coverage_residual != self.coverage_total:
            raise ValueError("transition coverage must partition the population")
        for index in range(1, len(outcomes)):
            prior_computation = self.computations[index - 1]
            prior = outcomes[index - 1]
            current = outcomes[index]
            if type(prior_computation.result) is TransitionApplied:
                if current.before_state_root != prior.after_state_root:
                    raise ValueError(
                        "sequential witness broken: later before-state must equal "
                        "prior applied after-state"
                    )
            else:
                if current.before_state_root != prior.before_state_root:
                    raise ValueError(
                        "sequential witness broken: non-applied transition must retain "
                        "the previous prestate"
                    )
        object.__setattr__(
            self,
            "population_root",
            leaf_hash(
                _POPULATION_DOMAIN,
                {
                    "member_effect_population_root": self.member_effect_population_root,
                    "attempt_population_root": self.attempt_population_root,
                    "affected_work_id": self.affected_work_id,
                    "computation_roots": [
                        computation.computation_root
                        for computation in self.computations
                    ],
                    "coverage_total": self.coverage_total,
                    "coverage_applied_or_no_write": self.coverage_applied_or_no_write,
                    "coverage_residual": self.coverage_residual,
                },
            ),
        )


def _empty_boundary_root() -> str:
    return leaf_hash(
        _BOUNDARY_DOMAIN,
        {
            "changed_paths": [],
            "allowed_prefixes": [],
            "covered_changed_paths": [],
            "unexplained_changed_paths": [],
        },
    )


def _outcome_shell(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    attempt: FinlandReplaceAttemptAccount,
    detail: str,
    before_state_root: str,
    after_state_root: str,
    candidate_after_state_root: str | None,
    before_node_count: int | None,
    after_node_count: int | None,
    resolved_target_path: tuple[tuple[str, str], ...] | None,
    receipt_root: str | None,
    audit_root: str | None,
    audit_status: str | None,
    boundary_root: str | None,
    exact_node_replace_postcondition_root: str | None,
    unexplained_boundary_path_count: int,
) -> FinlandStructuralReplaceTransitionOutcome:
    return FinlandStructuralReplaceTransitionOutcome(
        attempt_order=attempt.attempt_order,
        subject=subject,
        transition_instant=subject.transition_instant,
        label=attempt.label,
        member_identity=attempt.member_identity,
        member_effect_root=attempt.member_effect_root,
        attempt_root=attempt.attempt_root,
        admission_decision_root=attempt.admission_decision_root,
        operation_identity=attempt.binding.operation_identity,
        transaction_identity=attempt.binding.transaction_identity,
        declared_target_path=attempt.binding.declared_target_path,
        resolved_target_path=resolved_target_path,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        candidate_after_state_root=candidate_after_state_root,
        idempotence_account=attempt.idempotence_account,
        before_node_count=before_node_count,
        after_node_count=after_node_count,
        state_revision=attempt.binding.state_revision,
        receipt_root=receipt_root,
        audit_root=audit_root,
        audit_status=audit_status,
        boundary_root=boundary_root,
        exact_node_replace_postcondition_root=(
            exact_node_replace_postcondition_root
        ),
        unexplained_boundary_path_count=unexplained_boundary_path_count,
        detail=detail,
    )


def _empty_attempt_binding(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    state_revision: int,
    attempt_order: int,
) -> FinlandExactPrestateBinding:
    """Return the typed unavailable binding used after a failed pre-check."""

    return bind_finland_exact_prestate(
        subject=subject,
        member=member,
        affected_work_id=affected_work_id,
        immediate_state=None,
        state_revision=state_revision,
        attempt_order=attempt_order,
    )


def _build_attempt_account(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    binding: FinlandExactPrestateBinding,
    attempt_order: int,
    admission_attempt: FinlandAdmissionAttemptAccount | None,
    before_state_root: str,
    after_state_root: str,
    terminal: FinlandReplaceAttemptTerminal,
    detail: str,
    candidate_after_state_root: str | None = None,
    idempotence_account: FinlandExactReplaceIdempotenceAccount | None = None,
) -> FinlandReplaceAttemptAccount:
    """Build evidence after the transaction, never a mutation permission."""

    return FinlandReplaceAttemptAccount(
        subject=subject,
        attempt_order=attempt_order,
        label=member.label,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        binding=binding,
        admission_attempt=admission_attempt,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        candidate_after_state_root=candidate_after_state_root,
        idempotence_account=idempotence_account,
        terminal=terminal,
        detail=detail[:400] or "empty transaction detail",
    )


def _build_finland_structural_replace_transition(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    member: FinlandAmendmentMemberEffect,
    attempt_order: int,
    affected_work_id: str,
    immediate_state: IRNode | None,
    state_revision: int,
    admission_mode: PhaseLocalAdmissionMode,
    e2_capture: "FinlandE2CaptureBuffer | None",
    attempt_account_out: list[FinlandReplaceAttemptAccount] | None,
    live_witness_out: list[FinlandStructuralReplaceTransitionLiveWitness] | None,
) -> tuple[FinlandStructuralReplaceTransitionComputation, IRNode | None]:
    """Run one private exact-prestate transaction.

    The only mutation entry point is the witnessed call below.  The local
    admission object is consumed in this stack frame and is reduced to typed
    audit facts only after the call.
    """

    before_snapshot: ImmutableIRStateSnapshot | None = None
    before_capture_detail = ""
    if type(immediate_state) is IRNode:
        selected_node_root: str | None = None
        observed_after_node_root: str | None = None
        try:
            before_snapshot = ImmutableIRStateSnapshot(
                exclusively_owned_root=immediate_state
            )
            if before_snapshot.snapshot_root != before_snapshot.recompute_root():
                before_capture_detail = "immediate prestate root is not reproducible"
                before_snapshot = None
        except (IRStateSnapshotError, TypeError, ValueError) as error:
            before_capture_detail = str(error)[:200] or "immediate prestate capture failed"

    before_root = (
        _ZERO_HASH if before_snapshot is None else before_snapshot.snapshot_root
    )
    before_count = None if before_snapshot is None else before_snapshot.node_count
    resolved_path: tuple[tuple[str, str], ...] | None = None

    def _emit(
        computation: FinlandStructuralReplaceTransitionComputation,
        next_state: IRNode | None,
        *,
        attempt: FinlandReplaceAttemptAccount,
        before_tree: IRNode | None = None,
        after_tree: IRNode | None = None,
        live_witness: FinlandStructuralReplaceTransitionLiveWitness | None = None,
    ) -> tuple[FinlandStructuralReplaceTransitionComputation, IRNode | None]:
        if e2_capture is not None:
            from lawvm.finland.e2_shadow_history import (
                FinlandE2CaptureBuffer,
                record_finland_e2_transition_capture,
            )

            if type(e2_capture) is not FinlandE2CaptureBuffer:
                raise TypeError("e2_capture must be exactly FinlandE2CaptureBuffer")
            record_finland_e2_transition_capture(
                e2_capture,
                member=member,
                result=computation.result,
                outcome=computation.result.outcome,
                attempt=attempt,
                before_tree=before_tree,
                after_tree=after_tree,
                live_witness=live_witness,
            )
        return computation, next_state

    def _finish(
        *,
        binding: FinlandExactPrestateBinding,
        result_type: type[_StructuralReplaceTransitionResult],
        reason_code: str | None,
        detail: str,
        account_terminal: FinlandReplaceAttemptTerminal,
        admission_attempt: FinlandAdmissionAttemptAccount | None = None,
        admission_decision_root: str | None = None,
        admission_reason_code: str | None = None,
        admission_required_proofs: tuple[str, ...] = (),
        after_state_root: str = before_root,
        candidate_after_state_root: str | None = None,
        idempotence_account: FinlandExactReplaceIdempotenceAccount | None = None,
        after_node_count: int | None = before_count,
        next_state: IRNode | None = immediate_state,
        receipt_root: str | None = None,
        audit_root: str | None = None,
        audit_status: str | None = None,
        boundary_root: str | None = None,
        exact_node_replace_postcondition: (
            FinlandCheckedExactNodeReplacePostcondition | None
        ) = None,
        unexplained_boundary_path_count: int = 0,
        resolved: tuple[tuple[str, str], ...] | None = resolved_path,
        before_tree: IRNode | None = None,
        after_tree: IRNode | None = None,
        after_snapshot: ImmutableIRStateSnapshot | None = None,
        receipt: WriteReceipt | None = None,
        audit: ObservedWriteAudit | None = None,
        boundary: MutationBoundaryReport | None = None,
        native_path_for_witness: tuple[tuple[str, str], ...] | None = None,
    ) -> tuple[FinlandStructuralReplaceTransitionComputation, IRNode | None]:
        if admission_attempt is None and admission_decision_root is not None:
            admission_terminal = {
                FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED: (
                    FinlandAdmissionAttemptTerminal.ADMITTED
                ),
                FinlandReplaceAttemptTerminal.NO_WRITE: (
                    FinlandAdmissionAttemptTerminal.ADMITTED
                ),
                FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT: (
                    FinlandAdmissionAttemptTerminal.ADMITTED
                ),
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
            }.get(account_terminal)
            if admission_terminal is None:
                raise ValueError(
                    "FI_REPLACE_TRANSACTION_ADMISSION_TERMINAL_UNCLASSIFIED"
                )
            if admission_reason_code is None or not admission_required_proofs:
                raise ValueError(
                    "FI_REPLACE_TRANSACTION_ADMISSION_EVIDENCE_INCOMPLETE"
                )
            admission_attempt = FinlandAdmissionAttemptAccount(
                subject=subject,
                terminal=admission_terminal,
                rule_id=FINLAND_REPLACE_ATTEMPT_ADMISSION_RULE_ID,
                mode=admission_mode,
                reason_code=admission_reason_code,
                required_proofs=admission_required_proofs,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                binding_root=binding.binding_root,
                prestate_snapshot_root=binding.prestate_snapshot_root,
                operation_identity=binding.operation_identity,
                transaction_identity=binding.transaction_identity,
                decision_root=admission_decision_root,
            )
        attempt = _build_attempt_account(
            subject=subject,
            member=member,
            binding=binding,
            attempt_order=attempt_order,
            admission_attempt=admission_attempt,
            before_state_root=before_root,
            after_state_root=after_state_root,
            candidate_after_state_root=candidate_after_state_root,
            idempotence_account=idempotence_account,
            terminal=account_terminal,
            detail=detail,
        )
        if attempt_account_out is not None:
            attempt_account_out.append(attempt)
        live_witness: FinlandStructuralReplaceTransitionLiveWitness | None = None
        positive = result_type in {TransitionApplied, TransitionBenignNoWrite}
        if positive:
            if (
                before_snapshot is None
                or after_snapshot is None
                or receipt is None
                or audit is None
                or boundary is None
                or resolved is None
                or native_path_for_witness is None
                or exact_node_replace_postcondition is None
            ):
                raise ValueError("foldable transition lacks complete live witness bodies")
            live_witness = FinlandStructuralReplaceTransitionLiveWitness(
                attempt_order=attempt_order,
                attempt=attempt,
                subject=subject,
                transition_instant=subject.transition_instant,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                operation_identity=binding.operation_identity,
                transaction_identity=binding.transaction_identity,
                selected_candidate_root=(
                    binding.selected_candidate.candidate_root
                    if binding.selected_candidate is not None
                    else _ZERO_HASH
                ),
                canonical_legal_path=resolved,
                native_mutation_path=native_path_for_witness,
                before_snapshot=before_snapshot,
                after_snapshot=after_snapshot,
                receipt=receipt,
                audit=audit,
                boundary=boundary,
                exact_node_replace_postcondition=(
                    exact_node_replace_postcondition
                ),
            )
            if live_witness_out is not None:
                live_witness_out.append(live_witness)
        outcome = _outcome_shell(
            subject=subject,
            attempt=attempt,
            detail=detail,
            before_state_root=before_root,
            after_state_root=after_state_root,
            candidate_after_state_root=candidate_after_state_root,
            before_node_count=before_count,
            after_node_count=after_node_count,
            resolved_target_path=resolved,
            receipt_root=receipt_root,
            audit_root=audit_root,
            audit_status=audit_status,
            boundary_root=boundary_root,
            exact_node_replace_postcondition_root=(
                None
                if exact_node_replace_postcondition is None
                else exact_node_replace_postcondition.postcondition_root
            ),
            unexplained_boundary_path_count=unexplained_boundary_path_count,
        )
        reason_codes = () if positive else (reason_code or "transition_relation_failed",)
        failure_stage = reason_code or "transition_relation_failed"
        unresolved = (
            None
            if positive
            else RequiredReplaceEffectUnresolved(
                subject=subject,
                transition_instant=subject.transition_instant,
                outcome_root=outcome.outcome_root,
                attempt_root=attempt.attempt_root,
                binding_root=binding.binding_root,
                reason_codes=reason_codes,
                dependency_paths=("transition.relation",),
            )
        )
        result = result_type(
            outcome=outcome,
            unresolved=unresolved,
            reason_codes=reason_codes,
        )
        if not _is_transition_result(result):
            raise TypeError("transition result constructor is outside closed union")
        failure_evidence = (
            None
            if positive
            else FinlandStructuralReplaceFailureEvidence(
                subject=subject,
                transition_instant=subject.transition_instant,
                failure_stage=failure_stage,
                before_snapshot=before_snapshot,
                returned_snapshot=before_snapshot,
                candidate_snapshot=(
                    after_snapshot
                    if candidate_after_state_root is not None
                    else None
                ),
                receipt=receipt,
                audit=audit,
                boundary=boundary,
                rollback_root=(
                    None if before_snapshot is None else before_snapshot.snapshot_root
                ),
                rollback_disposition=(
                    FinlandStructuralReplaceRollbackDisposition
                    .ROLLED_BACK_NO_COMMITTED_OUTPUTS
                ),
                committed_receipt_count=0,
                committed_consequence_count=0,
                successor_count=0,
                detail=detail,
            )
        )
        computation = FinlandStructuralReplaceTransitionComputation(
            subject=subject,
            result=result,
            attempt=attempt,
            before_snapshot=before_snapshot,
            returned_snapshot=(
                after_snapshot if positive else before_snapshot
            ),
            live_witness=live_witness,
            failure_evidence=failure_evidence,
        )
        return _emit(
            computation,
            next_state,
            attempt=attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=live_witness,
        )

    if before_snapshot is None:
        try:
            binding = _empty_attempt_binding(
                subject=subject,
                member=member,
                affected_work_id=affected_work_id,
                state_revision=state_revision,
                attempt_order=attempt_order,
            )
        except (TypeError, ValueError) as error:
            raise ValueError(
                "FI_REPLACE_TRANSACTION_BINDING_UNAVAILABLE: "
                f"could not create unavailable binding: {error}"
            ) from error
        account_terminal = (
            FinlandReplaceAttemptTerminal.UNAVAILABLE
            if type(immediate_state) is not IRNode
            else FinlandReplaceAttemptTerminal.FAILED_BEFORE
        )
        detail = before_capture_detail or "immediate legal state is unavailable"
        return _finish(
            binding=binding,
            result_type=TransitionUnavailable,
            reason_code="immediate_prestate_unavailable",
            account_terminal=account_terminal,
            detail=detail,
        )

    try:
        binding = bind_finland_exact_prestate(
            subject=subject,
            member=member,
            affected_work_id=affected_work_id,
            immediate_state=immediate_state,
            state_revision=state_revision,
            attempt_order=attempt_order,
            prestate_snapshot=before_snapshot,
        )
    except (TypeError, ValueError) as error:
        # A checker or denominator failure is a failed terminal, not an
        # implicit admission.  Retain a typed unavailable binding as evidence.
        binding = _empty_attempt_binding(
            subject=subject,
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
        )
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="exact_prestate_check_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=f"exact prestate check failed: {str(error)[:300]}",
        )

    if binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE:
        return _finish(
            binding=binding,
            result_type=TransitionUnavailable,
            reason_code="binding_unavailable",
            account_terminal=FinlandReplaceAttemptTerminal.UNAVAILABLE,
            detail=binding.detail,
        )
    if (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
    ):
        return _finish(
            binding=binding,
            result_type=TransitionRejected,
            reason_code="binding_no_eligible_candidate",
            account_terminal=FinlandReplaceAttemptTerminal.BINDING_REJECTED,
            detail=binding.detail,
        )
    if (
        binding.terminal
        is FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
    ):
        return _finish(
            binding=binding,
            result_type=TransitionWithheld,
            reason_code="binding_withheld_ambiguous",
            account_terminal=FinlandReplaceAttemptTerminal.BINDING_REJECTED,
            detail=binding.detail,
        )
    if (
        binding.terminal is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        or binding.selected_candidate is None
    ):
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="binding_terminal_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="exact prestate binding did not yield one selected candidate",
        )
    if binding.prestate_snapshot_root != before_root:
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="binding_prestate_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="live prestate does not join exact binding commitment",
        )

    resolved_path = binding.selected_candidate.resolved_path
    if resolved_path is None:
        return _finish(
            binding=binding,
            result_type=TransitionUnavailable,
            reason_code="selected_target_path_unavailable",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="selected exact target has no legal resolved path",
        )
    declared_target_path = tuple(subject.target.address.path)
    intent = subject.construction.replace_value
    if (
        resolved_path != declared_target_path
        or binding.declared_target_path != declared_target_path
        or binding.selected_candidate.declared_target_path
        != declared_target_path
        or type(intent) is not Replace
        or type(intent.target) is not NodeTarget
        or intent.target.address.path != declared_target_path
    ):
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="selected_target_scope_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=(
                "selected candidate canonical address does not equal the "
                "declared target"
            ),
            resolved=None,
        )
    try:
        native_target = snapshot_native_mutation_path(
            binding.selected_candidate.snapshot_local_coordinate,
            legal_path=resolved_path,
        )
    except (TypeError, ValueError) as error:
        return _finish(
            binding=binding,
            result_type=TransitionUnavailable,
            reason_code="native_target_mapping_unavailable",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=f"selected native target path is unavailable: {str(error)[:300]}",
            resolved=resolved_path,
        )
    native_path = native_target.native_path
    # The snapshot checks the value; the witnessed write must start from the
    # captured immutable tree to carry its untouched occurrences forward.
    if immediate_state is None:
        raise AssertionError("invariant violated: immediate_state is not None")
    before_tree = immediate_state
    try:
        selected_node = resolve_required(before_tree, native_path)
        selected_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=selected_node
        )
    except (IRStateSnapshotError, TypeError, ValueError, KeyError, IndexError) as error:
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="selected_target_absent",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=f"selected target path is absent: {str(error)[:300]}",
            resolved=resolved_path,
            before_tree=before_tree,
        )
    selected_candidate = binding.selected_candidate
    if (
        selected_node.kind is not IRNodeKind.SECTION
        or selected_node.label != binding.label
        or selected_snapshot.snapshot_root != selected_candidate.target_subtree_root
    ):
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="selected_target_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="selected target node does not join exact candidate facts",
            resolved=resolved_path,
            before_tree=before_tree,
        )

    payload = subject.payload_snapshot.to_ir_node()
    payload_value_root = subject.payload_value_root
    replace_action_root = subject.construction.replace_action_root
    if (
        type(payload) is not IRNode
        or type(payload_value_root) is not str
        or not payload_value_root
        or type(replace_action_root) is not str
        or not replace_action_root
    ):
        return _finish(
            binding=binding,
            result_type=TransitionUnavailable,
            reason_code="compiled_replace_body_unavailable",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="closed Replace payload/action facts are unavailable",
            resolved=resolved_path,
            before_tree=before_tree,
        )

    # E2 base capture belongs to this transaction, immediately before the
    # local gate and the witnessed write.  It is audit evidence only.
    if e2_capture is not None:
        from lawvm.finland.e2_shadow_history import (
            FinlandE2CaptureBuffer,
            record_finland_e2_base_seed_content,
        )

        if type(e2_capture) is not FinlandE2CaptureBuffer:
            raise TypeError("e2_capture must be exactly FinlandE2CaptureBuffer")
        if e2_capture.next_expected_before_state_root != before_root:
            raise ValueError(
                "E2 transition expected root does not join the checked prestate"
            )
        if e2_capture.next_expected_state_revision != state_revision:
            raise ValueError(
                "E2 transition expected revision does not join the checked prestate"
            )
        record_finland_e2_base_seed_content(
            e2_capture,
            base_ir=before_tree,
            address_path=resolved_path,
        )

    # Fresh stack-local gate.  Nothing from this decision is retained as a
    # mutation permit; only its detached reason/proof facts enter evidence
    # after the witnessed call.
    admission = _admit_bound_attempt(
        subject=subject,
        member=member,
        binding=binding,
        mode=admission_mode,
    )
    if not admission.admitted:
        result_type, account_terminal = {
            FinlandAdmissionAttemptTerminal.REJECTED: (
                TransitionRejected,
                FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
            ),
            FinlandAdmissionAttemptTerminal.WITHHELD: (
                TransitionWithheld,
                FinlandReplaceAttemptTerminal.ADMISSION_WITHHELD,
            ),
            FinlandAdmissionAttemptTerminal.UNAVAILABLE: (
                TransitionUnavailable,
                FinlandReplaceAttemptTerminal.ADMISSION_UNAVAILABLE,
            ),
            FinlandAdmissionAttemptTerminal.CONTRADICTED: (
                TransitionContradicted,
                FinlandReplaceAttemptTerminal.ADMISSION_CONTRADICTED,
            ),
        }[admission.terminal]
        return _finish(
            binding=binding,
            result_type=result_type,
            reason_code=admission.reason_code,
            account_terminal=account_terminal,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=admission.reason_code,
            resolved=resolved_path,
            before_tree=before_tree,
        )

    try:
        write = replace_at_witnessed(
            before_tree,
            native_path,
            payload,
            op_id=member.member_identity,
            helper=_WITNESS_HELPER,
        )
    except (TypeError, ValueError, KeyError, IndexError) as error:
        detail = str(error)[:200] or "witnessed structural write failed"
        return _finish(
            binding=binding,
            result_type=TransitionUnavailable,
            reason_code="witnessed_write_unavailable",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=detail,
            resolved=resolved_path,
            before_tree=before_tree,
        )

    if type(write) is not WriteOutcome:
        raise TypeError(
            "FI_STRUCTURAL_REPLACE_WITNESSED_WRITE_RESULT_MALFORMED: "
            "replace_at_witnessed must return exactly WriteOutcome"
        )
    write_contradiction = _detached_write_evidence_contradiction(
        receipt=write.receipt,
        audit=write.audit,
        member_identity=member.member_identity,
        native_path=native_path,
    )
    try:
        after_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        snapshot_detail = str(error)[:200] or "after-state snapshot capture failed"
        detail = (
            snapshot_detail
            if write_contradiction is None
            else f"{write_contradiction}; returned tree unavailable: {snapshot_detail}"
        )
        return _finish(
            binding=binding,
            result_type=(
                TransitionUnavailable
                if write_contradiction is None
                else TransitionContradicted
            ),
            reason_code=(
                "after_state_snapshot_unavailable"
                if write_contradiction is None
                else "write_evidence_contradicted"
            ),
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=detail,
            after_state_root=before_root,
            after_node_count=before_count,
            receipt_root=structural_replace_receipt_root(write.receipt),
            audit_root=structural_replace_audit_root(write.audit),
            audit_status=write.audit.audit_status,
            resolved=resolved_path,
            before_tree=before_tree,
            after_tree=write.tree,
            receipt=write.receipt,
            audit=write.audit,
        )

    after_root = after_snapshot.snapshot_root
    after_count = after_snapshot.node_count
    boundary = build_mutation_boundary_report(
        before_tree,
        write.tree,
        (native_path,),
    )
    receipt_root = structural_replace_receipt_root(write.receipt)
    audit_root = structural_replace_audit_root(write.audit)
    boundary_root = structural_replace_boundary_root(boundary)
    unexplained = len(boundary.unexplained_changed_paths)

    if (
        write_contradiction is not None
        or write.audit.audit_status == "violation"
        or unexplained != 0
    ):
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code=(
                "write_evidence_contradicted"
                if write_contradiction is not None
                else "write_audit_or_boundary_contradicted"
            ),
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=(
                f"post-mutation write evidence failed: {write_contradiction}"
                if write_contradiction is not None
                else "post-mutation audit/boundary failed: "
                f"audit={write.audit.audit_status} unexplained={unexplained}"
            ),
            after_state_root=before_root,
            candidate_after_state_root=after_root,
            after_node_count=before_count,
            receipt_root=receipt_root,
            audit_root=audit_root,
            audit_status=write.audit.audit_status,
            boundary_root=boundary_root,
            unexplained_boundary_path_count=unexplained,
            resolved=resolved_path,
            before_tree=before_tree,
            after_tree=write.tree,
            after_snapshot=after_snapshot,
            receipt=write.receipt,
            audit=write.audit,
            boundary=boundary,
        )

    if after_root == before_root:
        from lawvm.finland.exact_node_replace_seal_adapter import (
            ExactNodeReplaceSealRejected,
            FinlandExactNodeReplacePostconditionKind,
            check_finland_exact_node_replace_checked_postcondition,
            require_checked_exact_node_replace_for_no_write_seal,
        )
        from lawvm.finland.exact_replace_idempotence_check import (
            check_finland_exact_replace_idempotence_account,
        )

        selected_node_root: str | None = None
        observed_after_node_root: str | None = None
        exact_node_replace_postcondition: (
            FinlandCheckedExactNodeReplacePostcondition | None
        ) = None
        core_error: str | None = None
        try:
            observed_after_node = resolve_required(write.tree, native_path)
            from lawvm.finland.exact_node_replace_seal_adapter import (
                attrs_inclusive_payload_value_root,
            )

            selected_node_root = attrs_inclusive_payload_value_root(selected_node)
            observed_after_node_root = attrs_inclusive_payload_value_root(
                observed_after_node
            )
            intent = subject.construction.replace_value
            if type(intent) is not Replace or type(intent.target) is not NodeTarget:
                raise ValueError("member does not retain a typed Replace NodeTarget")
            proposition = member.idempotence_proposition
            if type(proposition) is not FinlandExactReplaceIdempotenceProposition:
                raise ValueError("accepted member lacks its source-owned idempotence proposition")
            if proposition.member_identity != member.member_identity:
                raise ValueError("idempotence proposition does not join the member")
            if proposition.source_expression_member_root != member.source_expression_member_root:
                raise ValueError("idempotence proposition does not join the source member")

            validator_postcondition = (
                require_checked_exact_node_replace_for_no_write_seal(
                    subject=subject,
                    operation_id=member.member_identity,
                    subject_path=native_path,
                    subject_coordinate=selected_candidate.snapshot_local_coordinate,
                    payload_value_root=payload_value_root,
                    replace_action_root=replace_action_root,
                    before_state_root=before_root,
                    after_state_root=after_root,
                    before_tree=before_tree,
                    after_tree=write.tree,
                    receipt=write.receipt,
                    audit=write.audit,
                    population_complete=unexplained == 0
                    and write.audit.audit_status != "violation",
                    witness_helper=_WITNESS_HELPER,
                )
            )
            exact_node_replace_postcondition = (
                check_finland_exact_node_replace_checked_postcondition(
                    postcondition=validator_postcondition,
                    kind=FinlandExactNodeReplacePostconditionKind.BENIGN_NO_WRITE,
                    subject=subject,
                    operation_id=member.member_identity,
                    subject_path=native_path,
                    subject_coordinate=selected_candidate.snapshot_local_coordinate,
                    payload_value_root=payload_value_root,
                    replace_action_root=replace_action_root,
                    before_state_root=before_root,
                    after_state_root=after_root,
                    before_tree=before_tree,
                    after_tree=write.tree,
                    receipt=write.receipt,
                    audit=write.audit,
                    population_complete=unexplained == 0
                    and write.audit.audit_status != "violation",
                    witness_helper=_WITNESS_HELPER,
                )
            )
        except ExactNodeReplaceSealRejected as error:
            core_error = error.detail_text()
        except (TypeError, ValueError, KeyError, IndexError) as error:
            core_error = str(error)[:300] or "no-write witness is incomplete"

        try:
            intent = subject.construction.replace_value
            proposition = member.idempotence_proposition
            if type(intent) is not Replace or type(intent.target) is not NodeTarget:
                raise ValueError("member does not retain a typed Replace NodeTarget")
            if type(proposition) is not FinlandExactReplaceIdempotenceProposition:
                raise ValueError("accepted member lacks its source-owned idempotence proposition")
            if selected_node_root is None or observed_after_node_root is None:
                raise ValueError("no-write witness lacks an exact selected node")
            idempotence_account = FinlandExactReplaceIdempotenceAccount(
                subject_root=subject.subject_root,
                transition_instant=subject.transition_instant,
                member_identity=member.member_identity,
                member_effect_root=member.effect_root,
                operation_identity=binding.operation_identity,
                replace_action_root=replace_action_root,
                proposition=proposition,
                admission_decision_root=admission.decision_root,
                committed_prestate_root=binding.prestate_snapshot_root,
                before_state_root=before_root,
                selected_candidate_root=selected_candidate.candidate_root,
                selected_target_path=resolved_path,
                selected_node_root=selected_node_root,
                requested_payload_root=payload_value_root,
                observed_after_state_root=after_root,
                observed_candidate_selected_node_root=observed_after_node_root,
                receipt_root=receipt_root,
                audit_root=audit_root,
                boundary_root=boundary_root,
                receipt_op_id=write.receipt.op_id,
                audit_op_id=write.audit.op_id,
                witnessed_helper=write.receipt.helper,
                witnessed_action=write.receipt.action,
                audit_status=write.audit.audit_status,
                unexplained_boundary_path_count=unexplained,
                terminal=(
                    FinlandExactReplaceIdempotenceTerminal.PROVED
                    if core_error is None
                    and intent.kind is IntentKind.REPLACE
                    and intent.target.address.path == resolved_path
                    and payload_value_root == subject.payload_value_root
                    and before_root == binding.prestate_snapshot_root
                    and payload_value_root == selected_node_root
                    and observed_after_node_root == selected_node_root
                    else FinlandExactReplaceIdempotenceTerminal.REJECTED
                ),
                detail=(
                    "exact Replace payload equals selected prestate and observed node"
                    if core_error is None
                    and payload_value_root == selected_node_root
                    and observed_after_node_root == selected_node_root
                    else core_error
                    or "unchanged whole-state root lacks exact Replace idempotence equality"
                ),
            )
            _ = check_finland_exact_replace_idempotence_account(
                idempotence_account,
                subject=subject,
            )
        except (TypeError, ValueError, KeyError, IndexError) as error:
            return _finish(
                binding=binding,
                result_type=TransitionContradicted,
                reason_code="idempotence_account_contradicted",
                account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
                admission_decision_root=admission.decision_root,
                admission_reason_code=admission.reason_code,
                admission_required_proofs=admission.required_proofs,
                detail=f"no-write idempotence check failed: {str(error)[:300]}",
                after_state_root=before_root,
                candidate_after_state_root=after_root,
                after_node_count=before_count,
                receipt_root=receipt_root,
                audit_root=audit_root,
                audit_status=write.audit.audit_status,
                boundary_root=boundary_root,
                unexplained_boundary_path_count=unexplained,
                resolved=resolved_path,
                before_tree=before_tree,
                after_tree=write.tree,
                after_snapshot=after_snapshot,
                receipt=write.receipt,
                audit=write.audit,
                boundary=boundary,
            )
        if idempotence_account.terminal is not FinlandExactReplaceIdempotenceTerminal.PROVED:
            return _finish(
                binding=binding,
                result_type=TransitionContradicted,
                reason_code="benign_proof_rejected",
                account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
                admission_decision_root=admission.decision_root,
                admission_reason_code=admission.reason_code,
                admission_required_proofs=admission.required_proofs,
                detail=idempotence_account.detail,
                after_state_root=before_root,
                candidate_after_state_root=after_root,
                idempotence_account=idempotence_account,
                after_node_count=before_count,
                receipt_root=receipt_root,
                audit_root=audit_root,
                audit_status=write.audit.audit_status,
                boundary_root=boundary_root,
                unexplained_boundary_path_count=unexplained,
                resolved=resolved_path,
                before_tree=before_tree,
                after_tree=write.tree,
                after_snapshot=after_snapshot,
                receipt=write.receipt,
                audit=write.audit,
                boundary=boundary,
            )
        return _finish(
            binding=binding,
            result_type=TransitionBenignNoWrite,
            reason_code=None,
            account_terminal=FinlandReplaceAttemptTerminal.NO_WRITE,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=idempotence_account.detail,
            after_state_root=after_root,
            after_node_count=after_count,
            idempotence_account=idempotence_account,
            receipt_root=receipt_root,
            audit_root=audit_root,
            audit_status=write.audit.audit_status,
            boundary_root=boundary_root,
            resolved=resolved_path,
            before_tree=before_tree,
            after_tree=write.tree,
            after_snapshot=after_snapshot,
            receipt=write.receipt,
            audit=write.audit,
            boundary=boundary,
            native_path_for_witness=native_path,
            exact_node_replace_postcondition=exact_node_replace_postcondition,
        )

    _ = receipt_address_string(native_path)

    from lawvm.finland.exact_node_replace_seal_adapter import (
        ExactNodeReplaceSealRejected,
        FinlandExactNodeReplacePostconditionKind,
        check_finland_exact_node_replace_checked_postcondition,
        require_checked_exact_node_replace_for_applied_seal,
    )

    try:
        validator_postcondition = require_checked_exact_node_replace_for_applied_seal(
            subject=subject,
            operation_id=member.member_identity,
            subject_path=native_path,
            subject_coordinate=selected_candidate.snapshot_local_coordinate,
            payload_value_root=payload_value_root,
            replace_action_root=replace_action_root,
            before_state_root=before_root,
            after_state_root=after_root,
            before_tree=before_tree,
            after_tree=write.tree,
            receipt=write.receipt,
            audit=write.audit,
            population_complete=unexplained == 0 and write.audit.audit_status != "violation",
            witness_helper=_WITNESS_HELPER,
        )
        exact_node_replace_postcondition = (
            check_finland_exact_node_replace_checked_postcondition(
                postcondition=validator_postcondition,
                kind=FinlandExactNodeReplacePostconditionKind.APPLIED,
                subject=subject,
                operation_id=member.member_identity,
                subject_path=native_path,
                subject_coordinate=selected_candidate.snapshot_local_coordinate,
                payload_value_root=payload_value_root,
                replace_action_root=replace_action_root,
                before_state_root=before_root,
                after_state_root=after_root,
                before_tree=before_tree,
                after_tree=write.tree,
                receipt=write.receipt,
                audit=write.audit,
                population_complete=(
                    unexplained == 0
                    and write.audit.audit_status != "violation"
                ),
                witness_helper=_WITNESS_HELPER,
            )
        )
    except ExactNodeReplaceSealRejected as error:
        detail = error.detail_text()
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="applied_structural_frame_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=detail,
            after_state_root=before_root,
            candidate_after_state_root=after_root,
            after_node_count=before_count,
            receipt_root=receipt_root,
            audit_root=audit_root,
            audit_status=write.audit.audit_status,
            boundary_root=boundary_root,
            resolved=resolved_path,
            before_tree=before_tree,
            after_tree=write.tree,
            after_snapshot=after_snapshot,
            receipt=write.receipt,
            audit=write.audit,
            boundary=boundary,
        )
    except (TypeError, ValueError) as error:
        detail = f"post-mutation exact seal check failed: {str(error)[:300]}"
        return _finish(
            binding=binding,
            result_type=TransitionContradicted,
            reason_code="applied_seal_contradicted",
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=detail,
            after_state_root=before_root,
            candidate_after_state_root=after_root,
            after_node_count=before_count,
            receipt_root=receipt_root,
            audit_root=audit_root,
            audit_status=write.audit.audit_status,
            boundary_root=boundary_root,
            resolved=resolved_path,
            before_tree=before_tree,
            after_tree=write.tree,
            after_snapshot=after_snapshot,
            receipt=write.receipt,
            audit=write.audit,
            boundary=boundary,
        )

    return _finish(
        binding=binding,
        result_type=TransitionApplied,
        reason_code=None,
        account_terminal=FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
        admission_decision_root=admission.decision_root,
        admission_reason_code=admission.reason_code,
        admission_required_proofs=admission.required_proofs,
        detail="admitted Replace structural transition sealed; account evidence is nonauthorizing",
        after_state_root=after_root,
        after_node_count=after_count,
        next_state=write.tree,
        receipt_root=receipt_root,
        audit_root=audit_root,
        audit_status=write.audit.audit_status,
        boundary_root=boundary_root,
        resolved=resolved_path,
        before_tree=before_tree,
        after_tree=write.tree,
        after_snapshot=after_snapshot,
        receipt=write.receipt,
        audit=write.audit,
        boundary=boundary,
        native_path_for_witness=native_path,
        exact_node_replace_postcondition=exact_node_replace_postcondition,
    )


def seal_finland_structural_replace_transition_population(
    *,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    transition_context: FinlandStructuralReplaceTransitionContext,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: "FinlandE2CaptureBuffer | None" = None,
    replace_attempt_populations_out: list[FinlandReplaceAttemptPopulation] | None = None,
) -> FinlandStructuralReplaceTransitionSealResult:
    """Run checked-plan transactions and build complete private computations."""

    if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        raise TypeError(
            "checked_handoff must be exactly FinlandCheckedCompiledExactSectionReplace"
        )
    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "member_effect_population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    from lawvm.finland.amendment_member_effect_check import (
        check_finland_amendment_member_effect_population,
    )

    _ = check_finland_amendment_member_effect_population(
        member_effect_population
    )
    if type(transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "transition_context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    if state_revision != transition_context.initial_state_revision:
        raise ValueError("transition state revision does not join trusted context")
    try:
        _ = check_finland_compiled_replace_scope(
            checked_handoff.account, transition_context.scope_base,
        )
    except ValueError as error:
        raise FinlandStructuralReplaceAdmissionError(
            code="checked_base_scope_mismatch",
            field_path="checked_handoff.account.scope_base",
            repair=str(error),
        ) from error
    initial_snapshot: ImmutableIRStateSnapshot | None = None
    if immediate_state is not None:
        try:
            initial_snapshot = ImmutableIRStateSnapshot(
                exclusively_owned_root=immediate_state
            )
        except (IRStateSnapshotError, TypeError, ValueError) as error:
            raise ValueError(f"transition context prestate capture failed: {error}") from error
        if initial_snapshot.snapshot_root != transition_context.before_state_root:
            raise ValueError("transition context root does not join immediate state")
    from lawvm.finland.structural_replace_transition_check import (
        FinlandStructuralReplaceTransitionAgreement,
        FinlandStructuralReplaceTransitionDisagreement,
        check_finland_structural_replace_transition_computation,
        check_finland_structural_replace_transition_sequence,
    )
    if replace_attempt_populations_out is not None and type(
        replace_attempt_populations_out
    ) is not list:
        raise TypeError("replace_attempt_populations_out must be exactly list or None")

    current_state = immediate_state
    current_revision = state_revision
    attempts: list[FinlandReplaceAttemptAccount] = []
    live_witnesses: list[FinlandStructuralReplaceTransitionLiveWitness] = []
    computations: list[FinlandStructuralReplaceTransitionComputation] = []
    agreements: list[FinlandStructuralReplaceTransitionAgreement] = []
    affected_work_id = member_effect_population.request.affected_work_id
    product = transition_context.checked_plan.product
    if type(product) is not Produced:
        raise FinlandStructuralReplaceAdmissionError(
            code="checked_plan_not_produced",
            field_path="transition_context.checked_plan.product",
            repair="supply the positive Produced result admitted by route entry",
        )
    plan = product.plan
    if len(plan.members) != len(checked_handoff.account.member_terminals):
        raise FinlandStructuralReplaceAdmissionError(
            code="compiled_terminal_cardinality_mismatch",
            field_path="checked_handoff.account.member_terminals",
            repair="preserve one checked terminal for every checked plan member",
        )
    for order, plan_member in enumerate(plan.members):
        compiled_matches = tuple(
            terminal
            for terminal in checked_handoff.account.member_terminals
            if type(terminal) is CompiledExactSectionReplace
            and terminal.occurrence.occurrence_id == plan_member.occurrence_id
            and terminal.occurrence.construction.replace_action_root
            == plan_member.replace_action_root
        )
        if len(compiled_matches) != 1:
            raise FinlandStructuralReplaceAdmissionError(
                code="plan_member_compiled_join_not_unique",
                field_path=f"checked_plan.product.plan.members[{order}]",
                repair="supply exactly one paired occurrence/action checked terminal",
            )
        (compiled_terminal,) = compiled_matches
        compiled_occurrence = compiled_terminal.occurrence
        member_matches = tuple(
            member
            for member in member_effect_population.members
            if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
            and member.member_reference == compiled_occurrence.source.member
        )
        if len(member_matches) != 1:
            raise FinlandStructuralReplaceAdmissionError(
                code="plan_member_live_effect_join_not_unique",
                field_path=f"member_effect_population.members[{order}]",
                repair="join exactly one accepted live member effect to the occurrence/action",
            )
        member = member_matches[0]
        if member != compiled_terminal.source_relation.member_effect:
            raise FinlandStructuralReplaceAdmissionError(
                code="plan_member_live_effect_mismatch",
                field_path=f"member_effect_population.members[{order}]",
                repair="supply the exact source effect carried by the checked occurrence",
            )
        subject = FinlandPlannedExactSectionReplaceSubject.from_checked_inputs(
            checked_plan=transition_context.checked_plan,
            checked_handoff=checked_handoff,
            plan_member=plan_member,
            compiled_occurrence=compiled_occurrence,
        )
        computation, candidate_state = _build_finland_structural_replace_transition(
            subject=subject,
            member=member,
            attempt_order=order,
            affected_work_id=affected_work_id,
            immediate_state=current_state,
            state_revision=current_revision,
            admission_mode=admission_mode,
            e2_capture=e2_capture,
            attempt_account_out=attempts,
            live_witness_out=live_witnesses,
        )
        checked_computation = check_finland_structural_replace_transition_computation(
            computation=computation,
            member=member,
            checked_plan=transition_context.checked_plan,
            checked_handoff=checked_handoff,
        )
        if (
            type(checked_computation)
            is FinlandStructuralReplaceTransitionDisagreement
        ):
            disagreement = checked_computation
            raise ValueError(
                "FI_STRUCTURAL_REPLACE_TRANSITION_DISAGREEMENT: "
                f"{disagreement.path}: {disagreement.detail}"
            )
        if type(checked_computation) is not FinlandStructuralReplaceTransitionAgreement:
            raise TypeError("transition checker returned an unknown result species")
        current_state = candidate_state
        computations.append(computation)
        agreements.append(checked_computation)
        if type(computation.result) is TransitionApplied:
            current_revision += 1

    applied = sum(
        1
        for computation in computations
        if type(computation.result) in {TransitionApplied, TransitionBenignNoWrite}
    )
    attempt_population = FinlandReplaceAttemptPopulation(
        member_effect_population_root=member_effect_population.population_root,
        affected_work_id=affected_work_id,
        attempts=tuple(attempts),
        coverage_total=len(attempts),
        coverage_applied_or_no_write=sum(
            1
            for attempt in attempts
            if attempt.terminal
            in {
                FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
                FinlandReplaceAttemptTerminal.NO_WRITE,
            }
        ),
        coverage_residual=sum(
            1
            for attempt in attempts
            if attempt.terminal
            not in {
                FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
                FinlandReplaceAttemptTerminal.NO_WRITE,
            }
        ),
    )
    from lawvm.finland.phase_local_admission_check import (
        check_finland_replace_attempt_population,
    )

    _ = check_finland_replace_attempt_population(attempt_population)
    if replace_attempt_populations_out is not None:
        replace_attempt_populations_out.append(attempt_population)

    population = FinlandStructuralReplaceTransitionPopulation(
        member_effect_population_root=member_effect_population.population_root,
        attempt_population_root=attempt_population.population_root,
        affected_work_id=affected_work_id,
        computations=tuple(computations),
        coverage_total=len(computations),
        coverage_applied_or_no_write=applied,
        coverage_residual=len(computations) - applied,
    )
    checked_population = check_finland_structural_replace_transition_sequence(
        population=population,
        agreements=tuple(agreements),
        attempt_population=attempt_population,
        context=transition_context,
        checked_handoff=checked_handoff,
        member_effect_population=member_effect_population,
        initial_snapshot=initial_snapshot,
    )
    foldable_orders = tuple(
        computation.result.outcome.attempt_order
        for computation in computations
        if type(computation.result) in {TransitionApplied, TransitionBenignNoWrite}
    )
    witnessed_orders = tuple(witness.attempt_order for witness in live_witnesses)
    if witnessed_orders != foldable_orders:
        raise ValueError(
            "live witness population must contain exactly one witness per foldable outcome"
        )
    live_witness_population = FinlandStructuralReplaceTransitionLiveWitnessPopulation(
        member_effect_population_root=member_effect_population.population_root,
        affected_work_id=affected_work_id,
        witnesses=tuple(live_witnesses),
    )
    return FinlandStructuralReplaceTransitionSealResult(
        population=population,
        checked_population=checked_population,
        attempt_population=attempt_population,
        fold_state=current_state,
        live_witnesses=live_witness_population,
    )
