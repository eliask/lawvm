"""Typed state + audit for the Finland resolved-op apply fold.

``apply_ops_to_tree`` folds a list of resolved ops over a ``ReplayState``,
accumulating ops into *groups* (same target) and accounting for each group at
its boundary. The fold's mutable bookkeeping — the current group key, the ops
accumulated so far, and the live path hint — used to live as bare locals
mutated inline.

Reconstruction note (hostile-source / missing-spec compilation): without a source
spec, the apply loop's group-boundary semantics are part of what we must keep
auditable. Consolidating the bookkeeping into one typed object with explicit
transition methods (``advance_to``, ``record_apply_failed``, ``record_applied``)
makes the group lifecycle a named state machine rather than scattered
assignments, and the per-op :class:`ApplyOpAudit` gives the fold a per-decision
trail. The actual tree mutation (``apply_op``) and snapshot emission stay in the
caller — they close over the live ``state`` and many sinks — so this object owns
*only* the group bookkeeping, which is the part that is pure and self-contained.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import List, Optional, Tuple

from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_legal_operation_projection,
)
from lawvm.core.promotion_chain_carriers.hashing import JsonValue
from lawvm.core.provenance import MigrationEvent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.finland.ops import (
    OpType,
    ResolvedGroupKeyView,
    ResolvedOp,
    ScopeConfidence,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiLandedPathState,
    FiMutationBoundaryAccount,
)

PathHint = Tuple[Tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class AmendmentOpIdPopulationAccount:
    """Amendment-wide proof that timeline operation IDs are usable identities."""

    op_ids: tuple[str, ...] = ()
    blank_positions: tuple[int, ...] = ()
    duplicate_ids: tuple[tuple[str, tuple[int, ...]], ...] = ()

    def __post_init__(self) -> None:
        expected_blank_positions = tuple(
            index
            for index, op_id in enumerate(self.op_ids)
            if not op_id.strip()
        )
        positions_by_id: dict[str, list[int]] = {}
        for index, op_id in enumerate(self.op_ids):
            if op_id.strip():
                positions_by_id.setdefault(op_id, []).append(index)
        expected_duplicate_ids = tuple(
            (op_id, tuple(positions))
            for op_id, positions in sorted(positions_by_id.items())
            if len(positions) > 1
        )
        if self.blank_positions != expected_blank_positions:
            raise ValueError(
                "amendment operation-ID blank-position account is not derived "
                "from op_ids"
            )
        if self.duplicate_ids != expected_duplicate_ids:
            raise ValueError(
                "amendment operation-ID duplicate account is not derived from op_ids"
            )

    @property
    def valid(self) -> bool:
        return not self.blank_positions and not self.duplicate_ids

    @classmethod
    def from_resolved(
        cls,
        resolved: list[ResolvedOp],
    ) -> "AmendmentOpIdPopulationAccount":
        return cls.from_operation_ids(
            tuple(rop.op_id or "" for rop in resolved)
        )

    @classmethod
    def from_operation_ids(
        cls,
        op_ids: tuple[str, ...],
    ) -> "AmendmentOpIdPopulationAccount":
        """Account any complete amendment operation-ID population."""

        blank_positions = tuple(
            index for index, op_id in enumerate(op_ids) if not op_id.strip()
        )
        positions_by_id: dict[str, list[int]] = {}
        for index, op_id in enumerate(op_ids):
            if op_id.strip():
                positions_by_id.setdefault(op_id, []).append(index)
        duplicate_ids = tuple(
            (op_id, tuple(positions))
            for op_id, positions in sorted(positions_by_id.items())
            if len(positions) > 1
        )
        return cls(
            op_ids=op_ids,
            blank_positions=blank_positions,
            duplicate_ids=duplicate_ids,
        )


@dataclass(frozen=True, slots=True)
class TimelineCandidateIdentityRejection:
    """One final timeline candidate withheld by the identity gate."""

    item: LegalOperation
    candidate_position: int
    reason_code: str = "timeline_candidate_identity_population_unresolved"


def _mutation_event_projection(event: MutationEvent) -> dict[str, JsonValue]:
    parse_witness: JsonValue = None
    if event.operation_parse_witness is not None:
        resolution: JsonValue = None
        if event.operation_parse_witness.resolution is not None:
            resolution = {
                "resolver_rule_id": (
                    event.operation_parse_witness.resolution.resolver_rule_id
                ),
                "antecedent_span": (
                    event.operation_parse_witness.resolution.antecedent_span
                ),
                "context": event.operation_parse_witness.resolution.context,
            }
        parse_witness = {
            "rule_id": event.operation_parse_witness.rule_id,
            "source_span": event.operation_parse_witness.source_span,
            "resolution": resolution,
        }
    return {
        "op_id": event.op_id,
        "source_statute": event.source_statute,
        "action": event.action,
        "helper": event.helper,
        "outcome": event.outcome,
        "intrinsic_operation_id": event.intrinsic_operation_id,
        "operation_parse_witness": parse_witness,
        "resolved_target_path": event.resolved_target_path,
        "parent_path": event.parent_path,
        "declared_allowances": tuple(
            {
                "kind": allowance.kind,
                "paths": allowance.paths,
                "rule_id": allowance.rule_id,
                "note": allowance.note,
            }
            for allowance in event.declared_allowances
        ),
        "consumed_paths": event.consumed_paths,
        "created_paths": event.created_paths,
        "removed_paths": event.removed_paths,
        "replaced_paths": event.replaced_paths,
        "renumbered_paths": event.renumbered_paths,
        "placeholder_created_paths": event.placeholder_created_paths,
        "placeholder_consumed_paths": event.placeholder_consumed_paths,
        "used_fallback_tags": event.used_fallback_tags,
        "failure_reason": event.failure_reason,
        "reason_code": event.reason_code,
    }


def _write_audit_projection(audit: ObservedWriteAudit) -> dict[str, JsonValue]:
    return {
        "op_id": audit.op_id,
        "observed_changed_paths": audit.observed_changed_paths,
        "receipt_declared_paths": audit.receipt_declared_paths,
        "undeclared_paths": audit.undeclared_paths,
        "unobserved_declared_paths": audit.unobserved_declared_paths,
        "audit_status": audit.audit_status,
        "matched_rule_ids": audit.matched_rule_ids,
    }


def _write_receipt_projection(receipt: WriteReceipt) -> dict[str, JsonValue]:
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": receipt.bound_target_path,
        "landed_primary_path": receipt.landed_primary_path,
        "created_paths": receipt.created_paths,
        "replaced_paths": receipt.replaced_paths,
        "removed_paths": receipt.removed_paths,
        "consumed_paths": receipt.consumed_paths,
        "renumbered_paths": receipt.renumbered_paths,
        "placeholder_created_paths": receipt.placeholder_created_paths,
        "placeholder_consumed_paths": receipt.placeholder_consumed_paths,
        "recovery_rule_ids": receipt.recovery_rule_ids,
        "migration_rule_ids": receipt.migration_rule_ids,
        "fallback_rule_ids": receipt.fallback_rule_ids,
        "pre_hashes": dict(receipt.pre_hashes),
        "post_hashes": dict(receipt.post_hashes),
        "divergence_kind": (
            None
            if receipt.divergence_kind is None
            else receipt.divergence_kind.value
        ),
        "source_anchor": (
            None
            if receipt.source_anchor is None
            else receipt.source_anchor.as_jsonable()
        ),
    }


@dataclass(frozen=True, slots=True)
class AmendmentTransactionRollback:
    """Typed evidence moved out of authoritative sinks on amendment rollback."""

    mutation_events: tuple[MutationEvent, ...]
    write_audits: tuple[ObservedWriteAudit, ...]
    write_receipts: tuple[WriteReceipt, ...]
    migration_events: tuple[MigrationEvent, ...]

    def as_detail(self) -> dict[str, JsonValue]:
        return {
            "mutation_events": tuple(
                _mutation_event_projection(event)
                for event in self.mutation_events
            ),
            "write_audits": tuple(
                _write_audit_projection(audit) for audit in self.write_audits
            ),
            "write_receipts": tuple(
                _write_receipt_projection(receipt)
                for receipt in self.write_receipts
            ),
            "migration_events": tuple(
                {
                    "event_id": event.event_id,
                    "kind": event.kind,
                    "from_address": {
                        "path": event.from_address.path,
                        "special": (
                            None
                            if event.from_address.special is None
                            else event.from_address.special.value
                        ),
                        "ordinals": event.from_address.ordinals,
                        "root": event.from_address.root,
                    },
                    "to_address": {
                        "path": event.to_address.path,
                        "special": (
                            None
                            if event.to_address.special is None
                            else event.to_address.special.value
                        ),
                        "ordinals": event.to_address.ordinals,
                        "root": event.to_address.root,
                    },
                    "effective": event.effective,
                    "source_statute": event.source_statute,
                    "witness_present": event.witness is not None,
                    "witness_type": (
                        "" if event.witness is None else type(event.witness).__name__
                    ),
                }
                for event in self.migration_events
            ),
        }


@dataclass(frozen=True, slots=True)
class TimelineCandidateIdentityAdmission:
    """Total final-candidate partition at the timeline publication boundary."""

    input_items: tuple[LegalOperation, ...]
    accepted_items: tuple[LegalOperation, ...]
    rejected_items: tuple[TimelineCandidateIdentityRejection, ...]
    identity_account: AmendmentOpIdPopulationAccount
    findings: tuple[Finding, ...]
    input_count: int

    def __post_init__(self) -> None:
        if self.input_count != len(self.input_items):
            raise ValueError(
                "timeline candidate identity admission input count is not exact"
            )
        if len(self.accepted_items) + len(self.rejected_items) != self.input_count:
            raise ValueError(
                "timeline candidate identity admission lost an input candidate"
            )
        if self.identity_account.valid:
            if (
                self.accepted_items != self.input_items
                or self.rejected_items
                or self.findings
            ):
                raise ValueError(
                    "valid timeline candidate identity population was rejected"
                )
        else:
            if self.accepted_items or len(self.findings) != 1:
                raise ValueError(
                    "invalid timeline candidate identity population was admitted"
                )
            if tuple(row.item for row in self.rejected_items) != self.input_items:
                raise ValueError(
                    "invalid timeline candidate identity rejection changed item order"
                )
            if tuple(
                row.candidate_position for row in self.rejected_items
            ) != tuple(range(self.input_count)):
                raise ValueError(
                    "invalid timeline candidate identity rejection changed positions"
                )
        if self.identity_account.op_ids != tuple(
            operation.op_id for operation in self.input_items
        ):
            raise ValueError(
                "timeline candidate identity account does not cover input items"
            )


def _rejected_candidate_projection(operation: LegalOperation) -> dict[str, JsonValue]:
    """Project a rejected FI candidate completely without granting it authority."""

    scope = operation.scope_confidence
    if scope is not None and type(scope) is not ScopeConfidence:
        raise TypeError(
            "FI final timeline candidate carries a non-FI scope confidence"
        )
    projection = closed_legal_operation_projection(
        replace(operation, scope_confidence=None)
    )
    projection["scope_confidence"] = (
        None
        if scope is None
        else {
            "tag": scope.tag,
            "source": scope.source.value,
            "scope_resolution_confidence": scope.confidence.value,
            "resolved_chapter": scope.resolved_chapter,
            "fallback_reason": (
                None
                if scope.fallback_reason is None
                else scope.fallback_reason.value
            ),
            "rung_id": scope.rung_id,
        }
    )
    return projection


def admit_final_timeline_candidates(
    candidates: tuple[LegalOperation, ...],
    *,
    amendment_id: str,
) -> TimelineCandidateIdentityAdmission:
    """Admit all candidates only when their complete identity population closes."""

    account = AmendmentOpIdPopulationAccount.from_operation_ids(
        tuple(operation.op_id for operation in candidates)
    )
    if account.valid:
        return TimelineCandidateIdentityAdmission(
            input_items=candidates,
            accepted_items=candidates,
            rejected_items=(),
            identity_account=account,
            findings=(),
            input_count=len(candidates),
        )
    rejected = tuple(
        TimelineCandidateIdentityRejection(
            item=operation,
            candidate_position=position,
        )
        for position, operation in enumerate(candidates)
    )
    finding = Finding(
        kind="TIME.CANDIDATE_IDENTITY_UNRESOLVED",
        role="obligation",
        stage="temporal_postprocessing",
        source_statute=amendment_id,
        blocking=True,
        detail={
            "rule_id": (
                "fi.timeline.final_candidate_identity_population_required"
            ),
            "message": (
                "The complete post-elaboration amendment candidate ledger "
                "has blank or duplicate operation identities and was withheld."
            ),
            "op_ids": account.op_ids,
            "blank_positions": account.blank_positions,
            "duplicate_ids": account.duplicate_ids,
            "rejected_candidate_positions": tuple(
                row.candidate_position for row in rejected
            ),
            "rejected_reason_code": rejected[0].reason_code if rejected else "",
            "rejected_candidates": tuple(
                {
                    "candidate_position": row.candidate_position,
                    "reason_code": row.reason_code,
                    "operation": _rejected_candidate_projection(row.item),
                }
                for row in rejected
            ),
        },
    )
    return TimelineCandidateIdentityAdmission(
        input_items=candidates,
        accepted_items=(),
        rejected_items=rejected,
        identity_account=account,
        findings=(finding,),
        input_count=len(candidates),
    )


@dataclass(frozen=True, slots=True)
class PrimaryTimelineOwnership:
    """Monotone main-fold ownership that blocks later semantic reach-back."""

    op_id: str | None
    action: OpType
    target: LegalAddress | None

    def __post_init__(self) -> None:
        if type(self.action) is not OpType:
            raise TypeError("action must be exactly OpType")

    @classmethod
    def from_resolved(
        cls,
        resolved: list[ResolvedOp],
    ) -> tuple["PrimaryTimelineOwnership", ...]:
        """Close ownership over the complete resolved amendment population."""

        return tuple(
            cls(
                op_id=rop.op_id,
                action=rop.resolved_action_type,
                target=rop.resolved_target_address,
            )
            for rop in resolved
        )


@dataclass(frozen=True, slots=True)
class ApplyOpAudit:
    """One typed audit record per resolved op processed by the apply fold.

    The observable trail of the apply loop: every op that the fold considers
    produces exactly one of these, naming whether it was applied, whether the
    apply failed, or whether it was skipped (no apply pass required). Pure data,
    reconstructable from the op alone.
    """

    op_id: str
    description: str
    disposition: str  # "APPLIED" | "APPLY_FAILED" | "NO_APPLY_PASS"

    def __post_init__(self) -> None:
        if self.disposition not in ("APPLIED", "APPLY_FAILED", "NO_APPLY_PASS"):
            raise ValueError(f"unknown apply disposition {self.disposition!r}")


AppliedPathState = FiLandedPathState


@dataclass(frozen=True, slots=True)
class AppliedGroupMemberEvidence:
    """Process-local pairing of one resolved op with its landed-write proof."""

    rop: ResolvedOp
    disposition: str
    write_receipt: WriteReceipt | None
    write_audit: ObservedWriteAudit | None
    boundary_account: FiMutationBoundaryAccount
    path_states: tuple[AppliedPathState, ...] = ()
    exact_target_state: AppliedPathState | None = None
    migration_events: tuple[MigrationEvent, ...] = ()
    apply_sequence: int = 0
    full_tree_before: IRNode | None = None
    full_tree_after: IRNode | None = None

    def __post_init__(self) -> None:
        if self.disposition not in ("APPLIED", "APPLY_FAILED", "NO_APPLY_PASS"):
            raise ValueError(f"unknown apply disposition {self.disposition!r}")
        if (self.write_receipt is None) != (self.write_audit is None):
            raise ValueError(
                "FI_APPLY_GROUP_MEMBER_EVIDENCE_INCOMPLETE: "
                "receipt and observed-write audit must travel together"
            )
        if type(self.boundary_account) is not FiMutationBoundaryAccount:
            raise TypeError(
                "boundary_account must be exactly FiMutationBoundaryAccount"
            )
        if self.apply_sequence < 0:
            raise ValueError(
                "AppliedGroupMemberEvidence.apply_sequence must be non-negative"
            )


@dataclass(slots=True)
class ApplyGroupState:
    """Group-boundary bookkeeping for the resolved-op apply fold.

    Threads the mutable group values the fold carried as bare locals:

    - ``prev_group_key`` — the group key of the previous op, so a change marks a
      group boundary (at which the caller emits the previous group's snapshot).
    - ``group_rops`` — the ops accumulated in the current group.
    - ``group_path_hint`` — the live resolved path of the current group, refreshed
      after each apply so later ops in the group resolve against the moved tree.
    Mutation is confined to the explicit transition methods so the group
    lifecycle is one auditable state machine.
    """

    prev_group_key: Optional[ResolvedGroupKeyView] = None
    group_rops: List[ResolvedOp] = field(default_factory=list)
    group_path_hint: Optional[PathHint] = None
    audits: List[ApplyOpAudit] = field(default_factory=list)
    member_evidence: List[AppliedGroupMemberEvidence] = field(default_factory=list)
    next_apply_sequence: int = 1
    amendment_op_id_account: AmendmentOpIdPopulationAccount = field(
        default_factory=AmendmentOpIdPopulationAccount
    )

    def is_group_boundary(self, group_key: ResolvedGroupKeyView) -> bool:
        """Whether ``group_key`` opens a new group versus the current one."""
        return group_key != self.prev_group_key

    def start_group(self, group_key: ResolvedGroupKeyView) -> None:
        """Reset per-group accumulators for a freshly opened group."""
        self.group_rops = []
        self.prev_group_key = group_key
        self.group_path_hint = None
        self.member_evidence = []

    def set_path_hint(self, path_hint: Optional[PathHint]) -> None:
        """Update the current group's live resolved-path hint."""
        self.group_path_hint = path_hint

    def append_rop(
        self,
        rop: ResolvedOp,
        *,
        disposition: str,
        boundary_account: FiMutationBoundaryAccount,
        write_receipt: WriteReceipt | None = None,
        write_audit: ObservedWriteAudit | None = None,
        path_states: tuple[AppliedPathState, ...] = (),
        exact_target_state: AppliedPathState | None = None,
        migration_events: tuple[MigrationEvent, ...] = (),
        full_tree_before: IRNode | None = None,
        full_tree_after: IRNode | None = None,
    ) -> None:
        """Append a processed op to the current group and record its audit."""
        self.group_rops.append(rop)
        self.member_evidence.append(
            AppliedGroupMemberEvidence(
                rop=rop,
                disposition=disposition,
                write_receipt=write_receipt,
                write_audit=write_audit,
                boundary_account=boundary_account,
                path_states=path_states,
                exact_target_state=exact_target_state,
                migration_events=migration_events,
                full_tree_before=full_tree_before,
                full_tree_after=full_tree_after,
                apply_sequence=self.next_apply_sequence,
            )
        )
        self.next_apply_sequence += 1
        self.audits.append(
            ApplyOpAudit(
                op_id=rop.op_id or "",
                description=rop.description(),
                disposition=disposition,
            )
        )
