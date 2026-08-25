"""Finland-local structural Replace transition outcome (observation only).

For each admitted exact whole-section Replace attempt, execute one structural
mutation over the bound immediate legal state using Core ``tree_ops`` witnessed
primitives plus receipt / observed-write-audit / mutation-boundary substrate.
Seal one outcome value + account per attempt.  APPLIED seals additionally
require acceptance from ``lawvm.core.exact_node_replace_check`` via the FI seal
adapter (fail closed on non-Checked).  Does not activate serving, mint a
portable permit, or own history/PIT.  Selected-family ``ResolvedOp``
predecessor deletion is owned by the direct consumer cutover, not this module.

Consumes closed member-effect Replace bodies and ephemeral phase-local
admission decisions.  Direct source-order consumer folds sealed outcomes on
the maintained selected-family path.
"""


from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.ir import IRNode
from lawvm.core.mutation_boundary import (
    MutationBoundaryReport,
    build_mutation_boundary_report,
)
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.tree_ops import replace_at_witnessed
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBindingTerminal,
)
from lawvm.core.apply_seam import PhaseLocalAdmissionMode
from lawvm.finland.phase_local_admission import (
    FinlandPhaseLocalAdmissionDecision,
    FinlandReplaceAttemptAccount,
    FinlandReplaceAttemptPopulation,
    FinlandReplaceAttemptTerminal,
    build_finland_replace_attempt_population,
)
from lawvm.substrate.roots import leaf_hash

_OUTCOME_DOMAIN = "fi.structural_replace_transition_outcome.v1"
_POPULATION_DOMAIN = "fi.structural_replace_transition_population.v1"
_RECEIPT_DOMAIN = "fi.structural_replace_transition_receipt.v1"
_AUDIT_DOMAIN = "fi.structural_replace_transition_audit.v1"
_BOUNDARY_DOMAIN = "fi.structural_replace_transition_boundary.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID = (
    "fi.structural_replace_transition.exact_whole_section.v1"
)

class FinlandStructuralReplaceTransitionTerminal(StrEnum):
    """Exclusive total terminal for one structural Replace transition attempt."""

    APPLIED = "applied"
    NO_WRITE = "no_write"
    ADMISSION_ABSENT = "admission_absent"
    FAILED_BEFORE = "failed_before"
    FAILED_AFTER_DURING_AUDIT = "failed_after_during_audit"
    UNAVAILABLE = "unavailable"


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
            "pre_hashes": {
                key: receipt.pre_hashes[key] for key in sorted(receipt.pre_hashes)
            },
            "post_hashes": {
                key: receipt.post_hashes[key] for key in sorted(receipt.post_hashes)
            },
            "recovery_rule_ids": list(receipt.recovery_rule_ids),
            "migration_rule_ids": list(receipt.migration_rule_ids),
            "fallback_rule_ids": list(receipt.fallback_rule_ids),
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


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionOutcome:
    """Sealed structural Replace transition outcome value + account facts."""

    attempt_order: int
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
    terminal: FinlandStructuralReplaceTransitionTerminal
    detail: str
    outcome_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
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
        if type(self.terminal) is not FinlandStructuralReplaceTransitionTerminal:
            raise TypeError("outcome terminal must be exactly typed")

        if self.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
            if self.admission_decision_root is None:
                raise ValueError("applied requires a bound admission decision root")
            if self.receipt_root is None or self.audit_root is None or self.boundary_root is None:
                raise ValueError("applied requires receipt, audit, and boundary roots")
            if self.before_state_root == self.after_state_root:
                raise ValueError("applied cannot claim unchanged state")
            if self.audit_status not in {"clean", "qualified"}:
                raise ValueError("applied requires a non-violation audit")
            if self.unexplained_boundary_path_count != 0:
                raise ValueError("applied requires an empty unexplained boundary set")
            if self.resolved_target_path is None:
                raise ValueError("applied requires a resolved target path")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
            if self.admission_decision_root is None:
                raise ValueError("no_write requires a bound admission decision root")
            if self.before_state_root != self.after_state_root:
                raise ValueError("no_write requires unchanged state commitment")
            if self.receipt_root is None or self.audit_root is None or self.boundary_root is None:
                raise ValueError("no_write requires receipt, audit, and boundary roots")
            if self.audit_status not in {"clean", "qualified"}:
                raise ValueError("no_write requires a non-violation audit")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT:
            # Rejected admission may still bind a decision root; true absence
            # leaves the field None.  Either way state must stay unchanged and
            # no landed receipt may be retained.
            if self.before_state_root != self.after_state_root:
                raise ValueError("admission_absent must prove unchanged state")
            if self.receipt_root is not None or self.audit_root is not None:
                raise ValueError("admission_absent cannot carry a landed receipt/audit")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE:
            if self.before_state_root != self.after_state_root:
                raise ValueError("failed_before must prove unchanged state")
            if self.receipt_root is not None or self.audit_root is not None:
                raise ValueError("failed_before cannot carry a landed receipt/audit")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT:
            if self.before_state_root == self.after_state_root:
                raise ValueError(
                    "failed_after_during_audit cannot be relabeled as unchanged"
                )
            if self.receipt_root is None or self.audit_root is None or self.boundary_root is None:
                raise ValueError(
                    "failed_after_during_audit requires receipt/audit/boundary facts"
                )
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE:
            if self.before_state_root != self.after_state_root and self.before_state_root != _ZERO_HASH:
                if self.after_state_root != self.before_state_root:
                    raise ValueError("unavailable must not invent a divergent after-state")
            if self.receipt_root is not None or self.audit_root is not None:
                raise ValueError("unavailable cannot carry a landed receipt/audit")
        else:
            raise ValueError(f"unhandled transition terminal {self.terminal!r}")

        object.__setattr__(
            self,
            "outcome_root",
            leaf_hash(
                _OUTCOME_DOMAIN,
                {
                    "attempt_order": self.attempt_order,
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
                    "before_node_count": self.before_node_count,
                    "after_node_count": self.after_node_count,
                    "state_revision": self.state_revision,
                    "receipt_root": self.receipt_root,
                    "audit_root": self.audit_root,
                    "audit_status": self.audit_status,
                    "boundary_root": self.boundary_root,
                    "unexplained_boundary_path_count": self.unexplained_boundary_path_count,
                    "terminal": self.terminal.value,
                    "detail": self.detail,
                    "rule_id": FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionPopulation:
    """Ordered sealed transition outcomes for one closed Replace population."""

    member_effect_population_root: str
    attempt_population_root: str
    affected_work_id: str
    outcomes: tuple[FinlandStructuralReplaceTransitionOutcome, ...]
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
        _require_hash(self.attempt_population_root, "attempt_population_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.outcomes) is not tuple or not self.outcomes:
            raise ValueError("transition population requires at least one outcome")
        if any(
            type(outcome) is not FinlandStructuralReplaceTransitionOutcome
            for outcome in self.outcomes
        ):
            raise TypeError("outcomes must be FinlandStructuralReplaceTransitionOutcome")
        orders = tuple(outcome.attempt_order for outcome in self.outcomes)
        if orders != tuple(range(len(self.outcomes))):
            raise ValueError("outcomes must be contiguous source order starting at 0")
        labels = [outcome.label for outcome in self.outcomes]
        if len(set(labels)) != len(labels):
            raise ValueError("outcome labels must remain distinct in source order")
        if self.coverage_total != len(self.outcomes):
            raise ValueError("coverage_total must equal outcome count")
        applied = sum(
            1
            for outcome in self.outcomes
            if outcome.terminal
            in {
                FinlandStructuralReplaceTransitionTerminal.APPLIED,
                FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
            }
        )
        if applied != self.coverage_applied_or_no_write:
            raise ValueError("coverage_applied_or_no_write must match positive terminals")
        if self.coverage_applied_or_no_write + self.coverage_residual != self.coverage_total:
            raise ValueError("transition coverage must partition the population")
        for index in range(1, len(self.outcomes)):
            prior = self.outcomes[index - 1]
            current = self.outcomes[index]
            if prior.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
                if current.before_state_root != prior.after_state_root:
                    raise ValueError(
                        "sequential witness broken: later before-state must equal "
                        "prior applied after-state"
                    )
            elif prior.terminal is FinlandStructuralReplaceTransitionTerminal.NO_WRITE:
                if current.before_state_root != prior.before_state_root:
                    raise ValueError(
                        "sequential witness broken: no_write must leave later "
                        "before-state on the same commitment"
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
                    "outcome_roots": [outcome.outcome_root for outcome in self.outcomes],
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
    attempt: FinlandReplaceAttemptAccount,
    terminal: FinlandStructuralReplaceTransitionTerminal,
    detail: str,
    before_state_root: str,
    after_state_root: str,
    before_node_count: int | None,
    after_node_count: int | None,
    resolved_target_path: tuple[tuple[str, str], ...] | None,
    receipt_root: str | None,
    audit_root: str | None,
    audit_status: str | None,
    boundary_root: str | None,
    unexplained_boundary_path_count: int,
) -> FinlandStructuralReplaceTransitionOutcome:
    admission_root = None if attempt.admission is None else attempt.admission.decision_root
    return FinlandStructuralReplaceTransitionOutcome(
        attempt_order=attempt.attempt_order,
        label=attempt.label,
        member_identity=attempt.member_identity,
        member_effect_root=attempt.member_effect_root,
        attempt_root=attempt.attempt_root,
        admission_decision_root=admission_root,
        operation_identity=attempt.binding.operation_identity,
        transaction_identity=attempt.binding.transaction_identity,
        declared_target_path=attempt.binding.declared_target_path,
        resolved_target_path=resolved_target_path,
        before_state_root=before_state_root,
        after_state_root=after_state_root,
        before_node_count=before_node_count,
        after_node_count=after_node_count,
        state_revision=attempt.binding.state_revision,
        receipt_root=receipt_root,
        audit_root=audit_root,
        audit_status=audit_status,
        boundary_root=boundary_root,
        unexplained_boundary_path_count=unexplained_boundary_path_count,
        terminal=terminal,
        detail=detail,
    )


def _final_guard_ready(
    *,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandReplaceAttemptAccount,
    before_snapshot: ImmutableIRStateSnapshot,
) -> tuple[bool, str]:
    """Final pre-mutation proofs. Must remain adjacent to trusted mutation."""

    if attempt.admission is None or not attempt.admission.admitted:
        return False, "final guard: admission absent or not admitted"
    if type(attempt.admission) is not FinlandPhaseLocalAdmissionDecision:
        return False, "final guard: admission decision carrier is not typed"
    if (
        attempt.binding.terminal
        is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        or attempt.binding.selected_candidate is None
    ):
        return False, "final guard: exact-prestate candidate not selected"
    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        return False, "final guard: member effect is not accepted"
    intent = member.replace_intent
    if (
        type(intent) is not Replace
        or intent.kind is not IntentKind.REPLACE
        or type(intent.target) is not NodeTarget
        or member.payload is None
        or member.payload_value_root is None
        or member.replace_action_root is None
    ):
        return False, "final guard: closed Replace body incomplete"
    if attempt.member_effect_root != member.effect_root:
        return False, "final guard: member effect root join failed"
    if attempt.member_identity != member.member_identity:
        return False, "final guard: member identity join failed"
    if before_snapshot.snapshot_root != attempt.binding.prestate_snapshot_root:
        return False, "final guard: live prestate drifted from bound commitment"
    if before_snapshot.snapshot_root != attempt.before_state_root:
        return False, "final guard: attempt before-state does not join binding"
    selected = attempt.binding.selected_candidate
    leaf = selected.resolved_path[-1]
    declared_leaf = attempt.binding.declared_target_path[-1]
    if leaf != declared_leaf or leaf != ("section", attempt.label):
        return False, "final guard: resolved target is not the declared section"
    return True, "final guard proofs verified"


def build_finland_structural_replace_transition(
    *,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandReplaceAttemptAccount,
    immediate_state: IRNode | None,
    e2_capture: object | None = None,
) -> tuple[FinlandStructuralReplaceTransitionOutcome, IRNode | None]:
    """Seal one structural Replace transition from an attempt + working state.

    Returns ``(outcome, next_working_state)``.  The working state is a same-
    attempt transient copy used only to chain sequential witnesses; the caller's
    serving ``ReplayState.ir`` is never mutated here.

    When ``e2_capture`` is a Finland E2 capture buffer, private non-durable
    shadow facts are observed at this write boundary.  Observer off leaves
    serving behavior unchanged.
    """

    before_root = attempt.before_state_root
    before_count = attempt.binding.prestate_node_count
    resolved = (
        None
        if attempt.binding.selected_candidate is None
        else attempt.binding.selected_candidate.resolved_path
    )

    def _emit(
        outcome: FinlandStructuralReplaceTransitionOutcome,
        next_state: IRNode | None,
        *,
        before_tree: IRNode | None = None,
        after_tree: IRNode | None = None,
    ) -> tuple[FinlandStructuralReplaceTransitionOutcome, IRNode | None]:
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
                outcome=outcome,
                before_tree=before_tree,
                after_tree=after_tree,
            )
        return outcome, next_state

    if attempt.terminal is FinlandReplaceAttemptTerminal.UNAVAILABLE:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE,
                detail=attempt.detail,
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    if attempt.terminal is FinlandReplaceAttemptTerminal.FAILED_BEFORE:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail=attempt.detail,
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    if attempt.terminal in {
        FinlandReplaceAttemptTerminal.BINDING_REJECTED,
        FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
    } or attempt.admission is None or not attempt.admission.admitted:
        # Missing or rejected admission: typed terminal, unchanged commitment.
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT,
                detail=attempt.detail,
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    if type(immediate_state) is not IRNode:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE,
                detail="working immediate state unavailable for structural transition",
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    try:
        before_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=immediate_state)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail=(detail[:200] if detail else "before-state capture failed"),
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    if before_snapshot.snapshot_root != before_root:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail="working state drifted from the attempt before-state commitment",
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    # FINAL GUARD — directly adjacent to the trusted structural mutation below.
    # No semantic callbacks, global tree-op lookup mutation, or resolver reach-
    # back may occur between this check and ``replace_at_witnessed``.
    guard_ok, guard_detail = _final_guard_ready(
        member=member,
        attempt=attempt,
        before_snapshot=before_snapshot,
    )
    if not guard_ok:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail=guard_detail[:400],
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )

    if attempt.binding.selected_candidate is None:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail="final guard passed but selected candidate is absent",
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )
    if member.payload is None:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail="final guard passed but member payload is absent",
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )
    if member.payload_value_root is None or member.replace_action_root is None:
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
                detail="final guard passed but source-owned payload/action roots absent",
                before_state_root=before_root,
                after_state_root=before_root,
                before_node_count=before_count,
                after_node_count=before_count,
                resolved_target_path=resolved,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=None,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
        )
    selected_path = attempt.binding.selected_candidate.resolved_path
    before_tree = before_snapshot.to_ir_node()
    # Compiled member occurrence identity — never label/attempt-order locator.
    op_id = member.member_identity

    # Trusted structural mutation (Core tree_ops substrate; not a full kernel).
    try:
        write = replace_at_witnessed(
            before_tree,
            selected_path,
            member.payload,
            op_id=op_id,
            helper="finland.structural_replace_transition.replace_at_witnessed",
        )
    except (TypeError, ValueError, KeyError) as error:
        detail = str(error)
        failed_after = leaf_hash(
            "fi.structural_replace_transition_failed_after.v1",
            {
                "before_state_root": before_root,
                "detail": detail[:200],
            },
        )
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
                detail=(detail[:200] if detail else "trusted replace_at_witnessed failed"),
                before_state_root=before_root,
                after_state_root=failed_after,
                before_node_count=before_count,
                after_node_count=None,
                resolved_target_path=selected_path,
                receipt_root=None,
                audit_root=None,
                audit_status=None,
                boundary_root=_empty_boundary_root(),
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
            before_tree=before_tree,
        )

    try:
        after_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        failed_after = leaf_hash(
            "fi.structural_replace_transition_failed_after.v1",
            {
                "before_state_root": before_root,
                "detail": detail[:200],
            },
        )
        receipt_root = structural_replace_receipt_root(write.receipt)
        audit_root = structural_replace_audit_root(write.audit)
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
                detail=(detail[:200] if detail else "after-state snapshot capture failed"),
                before_state_root=before_root,
                after_state_root=failed_after,
                before_node_count=before_count,
                after_node_count=None,
                resolved_target_path=selected_path,
                receipt_root=receipt_root,
                audit_root=audit_root,
                audit_status=write.audit.audit_status,
                boundary_root=_empty_boundary_root(),
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
            before_tree=before_tree,
            after_tree=write.tree,
        )

    after_root = after_snapshot.snapshot_root
    after_count = after_snapshot.node_count
    boundary = build_mutation_boundary_report(
        before_tree,
        write.tree,
        (selected_path,),
    )
    receipt_root = structural_replace_receipt_root(write.receipt)
    audit_root = structural_replace_audit_root(write.audit)
    boundary_root = structural_replace_boundary_root(boundary)
    unexplained = len(boundary.unexplained_changed_paths)

    if write.audit.audit_status == "violation" or unexplained != 0:
        # Landed write diverged from declared target / receipt — cannot be
        # relabeled as no-write even if snapshot roots accidentally match.
        sealed_after = after_root
        if sealed_after == before_root:
            sealed_after = leaf_hash(
                "fi.structural_replace_transition_failed_after.v1",
                {
                    "before_state_root": before_root,
                    "receipt_root": receipt_root,
                    "audit_root": audit_root,
                    "boundary_root": boundary_root,
                },
            )
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
                detail=(
                    "post-mutation audit/boundary failed: "
                    f"audit={write.audit.audit_status} unexplained={unexplained}"
                )[:400],
                before_state_root=before_root,
                after_state_root=sealed_after,
                before_node_count=before_count,
                after_node_count=after_count,
                resolved_target_path=selected_path,
                receipt_root=receipt_root,
                audit_root=audit_root,
                audit_status=write.audit.audit_status,
                boundary_root=boundary_root,
                unexplained_boundary_path_count=unexplained,
            ),
            immediate_state,
            before_tree=before_tree,
            after_tree=write.tree,
        )

    if after_root == before_root:
        outcome = _outcome_shell(
            attempt=attempt,
            terminal=FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
            detail="admitted Replace is benign idempotent against exact prestate",
            before_state_root=before_root,
            after_state_root=after_root,
            before_node_count=before_count,
            after_node_count=after_count,
            resolved_target_path=selected_path,
            receipt_root=receipt_root,
            audit_root=audit_root,
            audit_status=write.audit.audit_status,
            boundary_root=boundary_root,
            unexplained_boundary_path_count=0,
        )
        return _emit(
            outcome,
            immediate_state,
            before_tree=before_tree,
            after_tree=write.tree,
        )

    # Touch receipt path address helper so address-string stability is exercised
    # on the production path (guard-liveness for receipt key surface).
    _ = receipt_address_string(selected_path)

    # Packet 3 / REPLACE-ASSURANCE-4: APPLIED sealing requires standalone core
    # checker acceptance against the source-owned payload/action roots.
    # Non-Checked results fail closed as FAILED_AFTER_DURING_AUDIT.
    # Projection TypeError/ValueError are unexpected defects and are not
    # normalized into that legal-domain terminal.
    from lawvm.finland.exact_node_replace_seal_adapter import (
        ExactNodeReplaceSealRejected,
        require_checked_exact_node_replace_for_applied_seal,
    )

    try:
        require_checked_exact_node_replace_for_applied_seal(
            operation_id=op_id,
            subject_path=selected_path,
            payload_value_root=member.payload_value_root,
            replace_action_root=member.replace_action_root,
            before_state_root=before_root,
            after_state_root=after_root,
            before_tree=before_tree,
            after_tree=write.tree,
            receipt=write.receipt,
            audit=write.audit,
            population_complete=unexplained == 0 and write.audit.audit_status != "violation",
        )
    except ExactNodeReplaceSealRejected as error:
        reject_detail = error.detail_text()
        sealed_after = after_root
        if sealed_after == before_root:
            sealed_after = leaf_hash(
                "fi.structural_replace_transition_failed_after.v1",
                {
                    "before_state_root": before_root,
                    "receipt_root": receipt_root,
                    "audit_root": audit_root,
                    "boundary_root": boundary_root,
                    "exact_node_replace_reject": reject_detail[:200],
                },
            )
        return _emit(
            _outcome_shell(
                attempt=attempt,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
                detail=reject_detail,
                before_state_root=before_root,
                after_state_root=sealed_after,
                before_node_count=before_count,
                after_node_count=after_count,
                resolved_target_path=selected_path,
                receipt_root=receipt_root,
                audit_root=audit_root,
                audit_status=write.audit.audit_status,
                boundary_root=boundary_root,
                unexplained_boundary_path_count=0,
            ),
            immediate_state,
            before_tree=before_tree,
            after_tree=write.tree,
        )

    outcome = _outcome_shell(
        attempt=attempt,
        terminal=FinlandStructuralReplaceTransitionTerminal.APPLIED,
        detail="admitted Replace structural transition sealed (observation-only)",
        before_state_root=before_root,
        after_state_root=after_root,
        before_node_count=before_count,
        after_node_count=after_count,
        resolved_target_path=selected_path,
        receipt_root=receipt_root,
        audit_root=audit_root,
        audit_status=write.audit.audit_status,
        boundary_root=boundary_root,
        unexplained_boundary_path_count=0,
    )
    return _emit(
        outcome,
        after_snapshot.to_ir_node(),
        before_tree=before_tree,
        after_tree=write.tree,
    )


def seal_finland_structural_replace_transition_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    attempt_population: FinlandReplaceAttemptPopulation | None = None,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
) -> tuple[FinlandStructuralReplaceTransitionPopulation, IRNode | None]:
    """Seal sequential outcomes and return the working after-state copy.

    When ``attempt_population`` is omitted, builds ephemeral attempt accounts
    first (binding + phase-local admission), then consumes them.  Serving IR is
    never mutated here; the returned IR is an exclusive working copy a later
    reviewed consumer may install after independent root revalidation.

    Optional ``e2_capture`` observes private non-durable shadow facts at each
    write boundary; observer off leaves serving behavior unchanged.
    """

    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "member_effect_population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    if attempt_population is None:
        attempt_population = build_finland_replace_attempt_population(
            member_effect_population=member_effect_population,
            immediate_state=immediate_state,
            state_revision=state_revision,
            admission_mode=admission_mode,
        )
    if type(attempt_population) is not FinlandReplaceAttemptPopulation:
        raise TypeError("attempt_population must be exactly FinlandReplaceAttemptPopulation")
    if attempt_population.member_effect_population_root != member_effect_population.population_root:
        raise ValueError("attempt population must join the member-effect population root")
    if len(attempt_population.attempts) != len(member_effect_population.members):
        raise ValueError("attempt count must equal member-effect member count")

    current_state = immediate_state
    outcomes: list[FinlandStructuralReplaceTransitionOutcome] = []
    for member, attempt in zip(
        member_effect_population.members,
        attempt_population.attempts,
        strict=True,
    ):
        if attempt.label != member.label:
            raise ValueError("attempt/member labels must join in source order")
        if attempt.member_identity != member.member_identity:
            raise ValueError("attempt/member identities must join in source order")
        if attempt.member_effect_root != member.effect_root:
            raise ValueError("attempt/member effect roots must join in source order")
        outcome, current_state = build_finland_structural_replace_transition(
            member=member,
            attempt=attempt,
            immediate_state=current_state,
            e2_capture=e2_capture,
        )
        outcomes.append(outcome)

    applied = sum(
        1
        for outcome in outcomes
        if outcome.terminal
        in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }
    )
    population = FinlandStructuralReplaceTransitionPopulation(
        member_effect_population_root=member_effect_population.population_root,
        attempt_population_root=attempt_population.population_root,
        affected_work_id=member_effect_population.request.affected_work_id,
        outcomes=tuple(outcomes),
        coverage_total=len(outcomes),
        coverage_applied_or_no_write=applied,
        coverage_residual=len(outcomes) - applied,
    )
    return population, current_state


def build_finland_structural_replace_transition_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    attempt_population: FinlandReplaceAttemptPopulation | None = None,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
) -> FinlandStructuralReplaceTransitionPopulation:
    """Build sequential sealed transition outcomes for one Replace population."""

    population, _fold_state = seal_finland_structural_replace_transition_population(
        member_effect_population=member_effect_population,
        immediate_state=immediate_state,
        state_revision=state_revision,
        attempt_population=attempt_population,
        admission_mode=admission_mode,
        e2_capture=e2_capture,
    )
    return population


def observe_finland_structural_replace_transition_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    attempt_population: FinlandReplaceAttemptPopulation | None = None,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
) -> FinlandStructuralReplaceTransitionPopulation:
    """Observation-only builder with production-path checker liveness."""

    population = build_finland_structural_replace_transition_population(
        member_effect_population=member_effect_population,
        immediate_state=immediate_state,
        state_revision=state_revision,
        attempt_population=attempt_population,
        admission_mode=admission_mode,
        e2_capture=e2_capture,
    )
    from lawvm.finland.structural_replace_transition_check import (
        check_finland_structural_replace_transition_population,
    )

    check_finland_structural_replace_transition_population(population)
    if population.authorizes_mutation or population.replay_authorized:
        raise RuntimeError("structural transition population must remain nonauthorizing")
    if population.grants_execution_permit:
        raise RuntimeError("structural transition population must not grant permits")
    return population
