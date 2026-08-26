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
from enum import StrEnum
from typing import ClassVar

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
from lawvm.core.tree_ops import replace_at_witnessed, resolve_required
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    snapshot_native_mutation_path,
    bind_finland_exact_prestate,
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

_OUTCOME_DOMAIN = "fi.structural_replace_transition_outcome.v3"
_POPULATION_DOMAIN = "fi.structural_replace_transition_population.v3"
_RECEIPT_DOMAIN = "fi.structural_replace_transition_receipt.v2"
_AUDIT_DOMAIN = "fi.structural_replace_transition_audit.v1"
_BOUNDARY_DOMAIN = "fi.structural_replace_transition_boundary.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)
_WITNESS_HELPER = "finland.structural_replace_transition.replace_at_witnessed"

FINLAND_STRUCTURAL_REPLACE_TRANSITION_RULE_ID = (
    "fi.structural_replace_transition.exact_whole_section.v2"
)

class FinlandStructuralReplaceTransitionTerminal(StrEnum):
    """Exclusive total terminal for one structural Replace transition attempt."""

    APPLIED = "applied"
    NO_WRITE = "no_write"
    ADMISSION_ABSENT = "admission_absent"
    FAILED_BEFORE = "failed_before"
    FAILED_AFTER_DURING_AUDIT = "failed_after_during_audit"
    UNAVAILABLE = "unavailable"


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

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.before_state_root, "before_state_root")
        if type(self.initial_state_revision) is not int or self.initial_state_revision < 0:
            raise TypeError("initial_state_revision must be a non-negative int")


@dataclass(frozen=True, slots=True)
class FinlandStructuralReplaceTransitionLiveWitness:
    """Ephemeral live bodies captured at one witnessed write boundary.

    This carrier is phase-local evidence only.  It is deliberately absent
    from every population root and is never serialized, retained as a permit,
    or consulted as mutation authority.
    """

    attempt_order: int
    attempt: FinlandReplaceAttemptAccount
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

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("live witness attempt_order must be non-negative")
        if type(self.attempt) is not FinlandReplaceAttemptAccount:
            raise TypeError("live witness attempt must be exactly FinlandReplaceAttemptAccount")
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

    population: "FinlandStructuralReplaceTransitionPopulation"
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
    candidate_after_state_root: str | None = None
    idempotence_account: FinlandExactReplaceIdempotenceAccount | None = None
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
            if self.idempotence_account is not None:
                raise ValueError("applied outcome carries idempotence evidence")
            if self.admission_decision_root is None:
                raise ValueError("applied requires a bound admission decision root")
            if self.receipt_root is None or self.audit_root is None or self.boundary_root is None:
                raise ValueError("applied requires receipt, audit, and boundary roots")
            if self.before_state_root == self.after_state_root:
                raise ValueError("applied cannot claim unchanged state")
            if self.candidate_after_state_root is not None:
                raise ValueError("applied cannot carry candidate after evidence")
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
            if self.candidate_after_state_root is not None:
                raise ValueError("no_write cannot carry candidate after evidence")
            if self.receipt_root is None or self.audit_root is None or self.boundary_root is None:
                raise ValueError("no_write requires receipt, audit, and boundary roots")
            if self.audit_status not in {"clean", "qualified"}:
                raise ValueError("no_write requires a non-violation audit")
            if (
                self.idempotence_account is None
                or self.idempotence_account.terminal
                is not FinlandExactReplaceIdempotenceTerminal.PROVED
            ):
                raise ValueError("no_write requires a proved exact Replace idempotence account")
            if self.resolved_target_path is None:
                raise ValueError("no_write requires a resolved target path")
            if self.unexplained_boundary_path_count != 0:
                raise ValueError("no_write requires an empty unexplained boundary set")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT:
            # Rejected admission may still bind a decision root; true absence
            # leaves the field None.  Either way state must stay unchanged and
            # no landed receipt may be retained.
            if self.before_state_root != self.after_state_root:
                raise ValueError("admission_absent must prove unchanged state")
            if self.receipt_root is not None or self.audit_root is not None:
                raise ValueError("admission_absent cannot carry a landed receipt/audit")
            if self.candidate_after_state_root is not None:
                raise ValueError("admission_absent cannot carry candidate after evidence")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE:
            if self.before_state_root != self.after_state_root:
                raise ValueError("failed_before must prove unchanged state")
            if self.receipt_root is not None or self.audit_root is not None:
                raise ValueError("failed_before cannot carry a landed receipt/audit")
            if self.candidate_after_state_root is not None:
                raise ValueError("failed_before cannot carry candidate after evidence")
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT:
            if self.before_state_root != self.after_state_root:
                raise ValueError("failed_after must retain committed prestate")
            if self.admission_decision_root is None:
                raise ValueError("failed_after requires evaluated admission evidence")
            if (
                self.idempotence_account is not None
                and self.idempotence_account.terminal
                is not FinlandExactReplaceIdempotenceTerminal.REJECTED
            ):
                raise ValueError("failed idempotence account must be rejected")
            # A write failure can occur before the witnessed primitive returns
            # its receipt/audit or an immutable candidate snapshot.  A
            # successful write carries the actual roots available at failure.
        elif self.terminal is FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE:
            if self.before_state_root != self.after_state_root:
                raise ValueError("unavailable must prove unchanged state")
            if self.receipt_root is not None or self.audit_root is not None:
                raise ValueError("unavailable cannot carry a landed receipt/audit")
            if self.candidate_after_state_root is not None:
                raise ValueError("unavailable cannot carry candidate after evidence")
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
            else:
                if current.before_state_root != prior.before_state_root:
                    raise ValueError(
                        "sequential witness broken: failed transaction must leave "
                        "later before-state on the same commitment"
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
    candidate_after_state_root: str | None,
    before_node_count: int | None,
    after_node_count: int | None,
    resolved_target_path: tuple[tuple[str, str], ...] | None,
    receipt_root: str | None,
    audit_root: str | None,
    audit_status: str | None,
    boundary_root: str | None,
    unexplained_boundary_path_count: int,
) -> FinlandStructuralReplaceTransitionOutcome:
    return FinlandStructuralReplaceTransitionOutcome(
        attempt_order=attempt.attempt_order,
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
        unexplained_boundary_path_count=unexplained_boundary_path_count,
        terminal=terminal,
        detail=detail,
    )


def _empty_attempt_binding(
    *,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    state_revision: int,
    attempt_order: int,
) -> FinlandExactPrestateBinding:
    """Return the typed unavailable binding used after a failed pre-check."""

    return bind_finland_exact_prestate(
        member=member,
        affected_work_id=affected_work_id,
        immediate_state=None,
        state_revision=state_revision,
        attempt_order=attempt_order,
    )


def _build_attempt_account(
    *,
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
    member: FinlandAmendmentMemberEffect,
    attempt_order: int,
    affected_work_id: str,
    immediate_state: IRNode | None,
    state_revision: int,
    admission_mode: PhaseLocalAdmissionMode,
    e2_capture: object | None,
    attempt_account_out: list[FinlandReplaceAttemptAccount] | None,
    live_witness_out: list[FinlandStructuralReplaceTransitionLiveWitness] | None,
) -> tuple[FinlandStructuralReplaceTransitionOutcome, IRNode | None]:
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
        outcome: FinlandStructuralReplaceTransitionOutcome,
        next_state: IRNode | None,
        *,
        attempt: FinlandReplaceAttemptAccount,
        before_tree: IRNode | None = None,
        after_tree: IRNode | None = None,
        live_witness: FinlandStructuralReplaceTransitionLiveWitness | None = None,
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
                attempt=attempt,
                before_tree=before_tree,
                after_tree=after_tree,
                live_witness=live_witness,
            )
        return outcome, next_state

    def _finish(
        *,
        binding: FinlandExactPrestateBinding,
        terminal: FinlandStructuralReplaceTransitionTerminal,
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
        unexplained_boundary_path_count: int = 0,
        resolved: tuple[tuple[str, str], ...] | None = resolved_path,
        before_tree: IRNode | None = None,
        after_tree: IRNode | None = None,
        after_snapshot: ImmutableIRStateSnapshot | None = None,
        receipt: WriteReceipt | None = None,
        audit: ObservedWriteAudit | None = None,
        boundary: MutationBoundaryReport | None = None,
        native_path_for_witness: tuple[tuple[str, str], ...] | None = None,
    ) -> tuple[FinlandStructuralReplaceTransitionOutcome, IRNode | None]:
        if admission_attempt is None and admission_decision_root is not None:
            admission_terminal = (
                FinlandAdmissionAttemptTerminal.ADMITTED
                if account_terminal
                in {
                    FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
                    FinlandReplaceAttemptTerminal.NO_WRITE,
                    FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
                }
                else FinlandAdmissionAttemptTerminal.REJECTED
            )
            if admission_reason_code is None or not admission_required_proofs:
                raise ValueError(
                    "FI_REPLACE_TRANSACTION_ADMISSION_EVIDENCE_INCOMPLETE"
                )
            admission_attempt = FinlandAdmissionAttemptAccount(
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
        if terminal in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }:
            if (
                before_snapshot is None
                or after_snapshot is None
                or receipt is None
                or audit is None
                or boundary is None
                or resolved is None
                or native_path_for_witness is None
            ):
                raise ValueError("foldable transition lacks complete live witness bodies")
            live_witness = FinlandStructuralReplaceTransitionLiveWitness(
                attempt_order=attempt_order,
                attempt=attempt,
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
            )
            if live_witness_out is not None:
                live_witness_out.append(live_witness)
        outcome = _outcome_shell(
            attempt=attempt,
            terminal=terminal,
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
            unexplained_boundary_path_count=unexplained_boundary_path_count,
        )
        return _emit(
            outcome,
            next_state,
            attempt=attempt,
            before_tree=before_tree,
            after_tree=after_tree,
            live_witness=live_witness,
        )

    if before_snapshot is None:
        try:
            binding = _empty_attempt_binding(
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
        terminal = (
            FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE
            if type(immediate_state) is not IRNode
            else FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE
        )
        account_terminal = (
            FinlandReplaceAttemptTerminal.UNAVAILABLE
            if terminal is FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE
            else FinlandReplaceAttemptTerminal.FAILED_BEFORE
        )
        detail = before_capture_detail or "immediate legal state is unavailable"
        return _finish(
            binding=binding,
            terminal=terminal,
            account_terminal=account_terminal,
            detail=detail,
        )

    try:
        binding = bind_finland_exact_prestate(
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
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
        )
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=f"exact prestate check failed: {str(error)[:300]}",
        )

    if binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.UNAVAILABLE,
            account_terminal=FinlandReplaceAttemptTerminal.UNAVAILABLE,
            detail=binding.detail,
        )
    if binding.terminal in {
        FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE,
        FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS,
    }:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT,
            account_terminal=FinlandReplaceAttemptTerminal.BINDING_REJECTED,
            detail=binding.detail,
        )
    if (
        binding.terminal is not FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        or binding.selected_candidate is None
    ):
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="exact prestate binding did not yield one selected candidate",
        )
    if binding.prestate_snapshot_root != before_root:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="live prestate does not join exact binding commitment",
        )

    resolved_path = binding.selected_candidate.resolved_path
    if resolved_path is None:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="selected exact target has no legal resolved path",
        )
    try:
        native_target = snapshot_native_mutation_path(
            binding.selected_candidate.snapshot_local_coordinate,
            legal_path=resolved_path,
        )
    except (TypeError, ValueError) as error:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail=f"selected native target path is unavailable: {str(error)[:300]}",
            resolved=resolved_path,
        )
    native_path = native_target.native_path
    before_tree = before_snapshot.to_ir_node()
    try:
        selected_node = resolve_required(before_tree, native_path)
        selected_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=selected_node
        )
    except (IRStateSnapshotError, TypeError, ValueError, KeyError, IndexError) as error:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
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
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_BEFORE,
            detail="selected target node does not join exact candidate facts",
            resolved=resolved_path,
            before_tree=before_tree,
        )

    payload = member.payload
    payload_value_root = member.payload_value_root
    replace_action_root = member.replace_action_root
    if (
        type(payload) is not IRNode
        or type(payload_value_root) is not str
        or not payload_value_root
        or type(replace_action_root) is not str
        or not replace_action_root
    ):
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_BEFORE,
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
        member=member,
        binding=binding,
        mode=admission_mode,
    )
    if not admission.admitted:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.ADMISSION_ABSENT,
            account_terminal=FinlandReplaceAttemptTerminal.ADMISSION_REJECTED,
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
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=detail,
            resolved=resolved_path,
            before_tree=before_tree,
        )

    try:
        after_snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=write.tree)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)[:200] or "after-state snapshot capture failed"
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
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
            boundary_root=_empty_boundary_root(),
            resolved=resolved_path,
            before_tree=before_tree,
            after_tree=write.tree,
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

    if write.audit.audit_status == "violation" or unexplained != 0:
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
            account_terminal=FinlandReplaceAttemptTerminal.FAILED_AFTER_DURING_AUDIT,
            admission_decision_root=admission.decision_root,
            admission_reason_code=admission.reason_code,
            admission_required_proofs=admission.required_proofs,
            detail=(
                "post-mutation audit/boundary failed: "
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
        )

    if after_root == before_root:
        from lawvm.finland.exact_node_replace_seal_adapter import (
            ExactNodeReplaceSealRejected,
            require_checked_exact_node_replace_for_no_write_seal,
        )
        from lawvm.finland.exact_replace_idempotence_check import (
            check_finland_exact_replace_idempotence_account,
        )

        selected_node_root: str | None = None
        observed_after_node_root: str | None = None
        try:
            observed_after_node = resolve_required(write.tree, native_path)
            from lawvm.finland.exact_node_replace_seal_adapter import (
                attrs_inclusive_payload_value_root,
            )

            selected_node_root = attrs_inclusive_payload_value_root(selected_node)
            observed_after_node_root = attrs_inclusive_payload_value_root(
                observed_after_node
            )
            intent = member.replace_intent
            if type(intent) is not Replace or type(intent.target) is not NodeTarget:
                raise ValueError("member does not retain a typed Replace NodeTarget")
            proposition = member.idempotence_proposition
            if type(proposition) is not FinlandExactReplaceIdempotenceProposition:
                raise ValueError("accepted member lacks its source-owned idempotence proposition")
            if proposition.member_identity != member.member_identity:
                raise ValueError("idempotence proposition does not join the member")
            if proposition.source_expression_member_root != member.source_expression_member_root:
                raise ValueError("idempotence proposition does not join the source member")

            core_error: str | None = None
            require_checked_exact_node_replace_for_no_write_seal(
                operation_id=member.member_identity,
                subject_path=native_path,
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
        except ExactNodeReplaceSealRejected as error:
            core_error = error.detail_text()
        except (TypeError, ValueError, KeyError, IndexError) as error:
            core_error = str(error)[:300] or "no-write witness is incomplete"

        try:
            intent = member.replace_intent
            proposition = member.idempotence_proposition
            if type(intent) is not Replace or type(intent.target) is not NodeTarget:
                raise ValueError("member does not retain a typed Replace NodeTarget")
            if type(proposition) is not FinlandExactReplaceIdempotenceProposition:
                raise ValueError("accepted member lacks its source-owned idempotence proposition")
            if selected_node_root is None or observed_after_node_root is None:
                raise ValueError("no-write witness lacks an exact selected node")
            idempotence_account = FinlandExactReplaceIdempotenceAccount(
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
                    and intent.payload is payload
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
            check_finland_exact_replace_idempotence_account(idempotence_account)
        except (TypeError, ValueError, KeyError, IndexError) as error:
            return _finish(
                binding=binding,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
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
            )
        if idempotence_account.terminal is not FinlandExactReplaceIdempotenceTerminal.PROVED:
            return _finish(
                binding=binding,
                terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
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
            )
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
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
        )

    _ = receipt_address_string(native_path)

    from lawvm.finland.exact_node_replace_seal_adapter import (
        ExactNodeReplaceSealRejected,
        require_checked_exact_node_replace_for_applied_seal,
    )

    try:
        require_checked_exact_node_replace_for_applied_seal(
            operation_id=member.member_identity,
            subject_path=native_path,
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
    except ExactNodeReplaceSealRejected as error:
        detail = error.detail_text()
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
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
        )
    except (TypeError, ValueError) as error:
        detail = f"post-mutation exact seal check failed: {str(error)[:300]}"
        return _finish(
            binding=binding,
            terminal=FinlandStructuralReplaceTransitionTerminal.FAILED_AFTER_DURING_AUDIT,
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
        )

    return _finish(
        binding=binding,
        terminal=FinlandStructuralReplaceTransitionTerminal.APPLIED,
        account_terminal=FinlandReplaceAttemptTerminal.APPLIED_CANDIDATE_SELECTED,
        admission_decision_root=admission.decision_root,
        admission_reason_code=admission.reason_code,
        admission_required_proofs=admission.required_proofs,
        detail="admitted Replace structural transition sealed; account evidence is nonauthorizing",
        after_state_root=after_root,
        after_node_count=after_count,
        next_state=after_snapshot.to_ir_node(),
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
    )


def build_finland_structural_replace_transition(
    *,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    immediate_state: IRNode | None,
    state_revision: int,
    attempt_order: int = 0,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
) -> tuple[FinlandStructuralReplaceTransitionOutcome, IRNode | None]:
    """Build one transaction outcome and return its private fold state."""

    return _build_finland_structural_replace_transition(
        member=member,
        attempt_order=attempt_order,
        affected_work_id=affected_work_id,
        immediate_state=immediate_state,
        state_revision=state_revision,
        admission_mode=admission_mode,
        e2_capture=e2_capture,
        attempt_account_out=None,
        live_witness_out=None,
    )


def seal_finland_structural_replace_transition_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    transition_context: FinlandStructuralReplaceTransitionContext,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
    replace_attempt_populations_out: list[FinlandReplaceAttemptPopulation] | None = None,
) -> FinlandStructuralReplaceTransitionSealResult:
    """Run source-order transactions and build post-transaction evidence."""

    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "member_effect_population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    from lawvm.finland.amendment_member_effect_check import (
        check_finland_amendment_member_effect_population,
    )

    check_finland_amendment_member_effect_population(member_effect_population)
    if type(transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "transition_context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    if state_revision != transition_context.initial_state_revision:
        raise ValueError("transition state revision does not join trusted context")
    if immediate_state is not None:
        try:
            immediate_root = ImmutableIRStateSnapshot(
                exclusively_owned_root=immediate_state
            ).snapshot_root
        except (IRStateSnapshotError, TypeError, ValueError) as error:
            raise ValueError(f"transition context prestate capture failed: {error}") from error
        if immediate_root != transition_context.before_state_root:
            raise ValueError("transition context root does not join immediate state")
    from lawvm.finland.structural_replace_transition_check import (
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
    outcomes: list[FinlandStructuralReplaceTransitionOutcome] = []
    affected_work_id = member_effect_population.request.affected_work_id
    for order, member in enumerate(member_effect_population.members):
        outcome, current_state = _build_finland_structural_replace_transition(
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
        outcomes.append(outcome)
        if outcome.terminal is FinlandStructuralReplaceTransitionTerminal.APPLIED:
            current_revision += 1

    applied = sum(
        1
        for outcome in outcomes
        if outcome.terminal
        in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }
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

    check_finland_replace_attempt_population(attempt_population)
    if replace_attempt_populations_out is not None:
        replace_attempt_populations_out.append(attempt_population)

    population = FinlandStructuralReplaceTransitionPopulation(
        member_effect_population_root=member_effect_population.population_root,
        attempt_population_root=attempt_population.population_root,
        affected_work_id=affected_work_id,
        outcomes=tuple(outcomes),
        coverage_total=len(outcomes),
        coverage_applied_or_no_write=applied,
        coverage_residual=len(outcomes) - applied,
    )
    check_finland_structural_replace_transition_sequence(
        population=population,
        attempt_population=attempt_population,
        context=transition_context,
    )
    foldable_orders = tuple(
        outcome.attempt_order
        for outcome in outcomes
        if outcome.terminal
        in {
            FinlandStructuralReplaceTransitionTerminal.APPLIED,
            FinlandStructuralReplaceTransitionTerminal.NO_WRITE,
        }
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
        attempt_population=attempt_population,
        fold_state=current_state,
        live_witnesses=live_witness_population,
    )


def build_finland_structural_replace_transition_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    transition_context: FinlandStructuralReplaceTransitionContext,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
    replace_attempt_populations_out: list[FinlandReplaceAttemptPopulation] | None = None,
) -> FinlandStructuralReplaceTransitionPopulation:
    """Build sequential transaction outcomes for one Replace population."""

    seal_result = seal_finland_structural_replace_transition_population(
        member_effect_population=member_effect_population,
        immediate_state=immediate_state,
        state_revision=state_revision,
        transition_context=transition_context,
        admission_mode=admission_mode,
        e2_capture=e2_capture,
        replace_attempt_populations_out=replace_attempt_populations_out,
    )
    return seal_result.population


def observe_finland_structural_replace_transition_population(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    immediate_state: IRNode | None,
    state_revision: int,
    transition_context: FinlandStructuralReplaceTransitionContext,
    admission_mode: PhaseLocalAdmissionMode = "observe",
    e2_capture: object | None = None,
    replace_attempt_populations_out: list[FinlandReplaceAttemptPopulation] | None = None,
) -> FinlandStructuralReplaceTransitionPopulation:
    """Checked transaction-population builder with evidence liveness."""

    population = build_finland_structural_replace_transition_population(
        member_effect_population=member_effect_population,
        immediate_state=immediate_state,
        state_revision=state_revision,
        transition_context=transition_context,
        admission_mode=admission_mode,
        e2_capture=e2_capture,
        replace_attempt_populations_out=replace_attempt_populations_out,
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
