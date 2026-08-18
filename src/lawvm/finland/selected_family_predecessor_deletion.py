"""Selected-family predecessor-read deletion for 2026/87 sections 3 and 4.

The selected-family serving apply consumes ``CanonicalIntent.Replace``
from the admitted member.  It does not read ``ResolvedOp.intent`` or
``AmendmentOp.lo`` action/target/payload fields.  Generic ``PhaseResult``,
unrelated ``ResolvedOp`` families, ``replay_xml``, ``ProvisionTimeline``,
and ``materialize_pit_ex`` remain.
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
    """Census of deleted predecessor reads on the serving apply path."""

    affecting_work_id: str
    affected_work_id: str
    labels: tuple[str, ...]
    deleted_reads: tuple[str, ...]
    incumbent_resolved_op_retained: bool
    generic_phase_result_retained: bool
    unrelated_resolved_op_families_retained: bool
    replay_xml_retained: bool
    provision_timeline_retained: bool
    materialize_pit_ex_retained: bool

    def __post_init__(self) -> None:
        if self.affecting_work_id != SELECTED_FAMILY_AFFECTING_WORK_ID:
            raise ValueError("deletion census is scoped to 2026/87")
        if self.affected_work_id != SELECTED_FAMILY_AFFECTED_WORK_ID:
            raise ValueError("deletion census is scoped to 2023/127")
        if self.labels != SELECTED_FAMILY_LABELS:
            raise ValueError("deletion census is scoped to sections 3 and 4")
        if self.incumbent_resolved_op_retained:
            raise ValueError("selected-family serving apply must not retain predecessor reads")
        if not (
            self.generic_phase_result_retained
            and self.unrelated_resolved_op_families_retained
            and self.replay_xml_retained
            and self.provision_timeline_retained
            and self.materialize_pit_ex_retained
        ):
            raise ValueError("generic serving surfaces must remain")


def selected_family_predecessor_deletion() -> SelectedFamilyPredecessorDeletion:
    """Return the closed deletion census for the selected family."""

    return SelectedFamilyPredecessorDeletion(
        affecting_work_id=SELECTED_FAMILY_AFFECTING_WORK_ID,
        affected_work_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        labels=SELECTED_FAMILY_LABELS,
        deleted_reads=PREDECESSOR_SEMANTIC_READS,
        incumbent_resolved_op_retained=False,
        generic_phase_result_retained=True,
        unrelated_resolved_op_families_retained=True,
        replay_xml_retained=True,
        provision_timeline_retained=True,
        materialize_pit_ex_retained=True,
    )
