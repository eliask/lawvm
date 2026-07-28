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

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.provenance import MigrationEvent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.finland.ops import OpType, ResolvedGroupKeyView, ResolvedOp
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
