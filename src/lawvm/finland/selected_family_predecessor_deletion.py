"""Selected-family predecessor-read deletion for 2026/87 sections 3 and 4.

The new member-effect / prestate / admission / apply path must not
reconstruct ``CanonicalIntent.Replace`` from ``ResolvedOp.intent``,
``AmendmentOp.lo``, or raw parser objects.  The selected-family apply
consumer reads ``member.action`` after an ``ADMITTED`` row.  Incumbent
``ResolvedOp.from_amendment_op`` remains the serving lowerer until
parity, route-liveness, and deletion-release checks pass.
"""

from __future__ import annotations

from dataclasses import dataclass

SELECTED_FAMILY_AFFECTING_WORK_ID = "2026/87"
SELECTED_FAMILY_AFFECTED_WORK_ID = "2023/127"
SELECTED_FAMILY_LABELS = ("3", "4")

PREDECESSOR_SEMANTIC_READS = (
    "ResolvedOp.intent",
    "ResolvedOp.op.lo.target",
    "ResolvedOp.op.lo.payload",
    "AmendmentOp.lo.target",
    "AmendmentOp.lo as Replace source",
)


@dataclass(frozen=True, slots=True)
class SelectedFamilyPredecessorDeletion:
    """Census of deleted predecessor reads on the new owner path."""

    affecting_work_id: str
    affected_work_id: str
    labels: tuple[str, ...]
    deleted_reads: tuple[str, ...]
    incumbent_resolved_op_retained: bool

    def __post_init__(self) -> None:
        if self.affecting_work_id != SELECTED_FAMILY_AFFECTING_WORK_ID:
            raise ValueError("deletion census is scoped to 2026/87")
        if self.affected_work_id != SELECTED_FAMILY_AFFECTED_WORK_ID:
            raise ValueError("deletion census is scoped to 2023/127")
        if self.labels != SELECTED_FAMILY_LABELS:
            raise ValueError("deletion census is scoped to sections 3 and 4")
        if not self.incumbent_resolved_op_retained:
            raise ValueError("serving ResolvedOp must remain until cutover checks pass")


def selected_family_predecessor_deletion() -> SelectedFamilyPredecessorDeletion:
    """Return the closed deletion census for the selected family."""

    return SelectedFamilyPredecessorDeletion(
        affecting_work_id=SELECTED_FAMILY_AFFECTING_WORK_ID,
        affected_work_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        labels=SELECTED_FAMILY_LABELS,
        deleted_reads=PREDECESSOR_SEMANTIC_READS,
        incumbent_resolved_op_retained=True,
    )
