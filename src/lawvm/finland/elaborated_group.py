"""Finland-local elaboration carrier for Stage-2 payload processing."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode

if TYPE_CHECKING:
    from lawvm.core.payload_surface import PayloadSurface
    from lawvm.finland.ops import AmendmentOp
    from lawvm.finland.payload_normalize import PayloadCompletenessWitness, SubsectionSlotAssignmentResult
    from lawvm.finland.subsection_context_account import (
        SubsectionReplacePreparationFailure,
        SubsectionReplacePreparationFrame,
    )

@dataclass(frozen=True)
class ElaboratedGroup:
    """Finland elaboration output, ready for frontend-local lowering."""

    muutos_ir: IRNode | None
    cross_ir: IRNode | None
    group_ops: tuple["AmendmentOp", ...]
    remapped_target_norm: str
    slot_assignment: "SubsectionSlotAssignmentResult | None"
    source_pathologies: tuple[SourcePathology, ...]
    was_filtered: bool = False
    payload_surface: "PayloadSurface | None" = None
    payload_completeness: "PayloadCompletenessWitness | None" = None
    # Process-local preparation frame for Approach A carried-context account.
    # Non-granting; absent when the group is outside the bounded domain.
    subsection_replace_preparation: "SubsectionReplacePreparationFrame | None" = None
    subsection_replace_preparation_failure: (
        "SubsectionReplacePreparationFailure | None"
    ) = None


def build_elaborated_group(
    muutos_ir: IRNode | None,
    cross_ir: IRNode | None,
    group_ops: list["AmendmentOp"],
    remapped_target_norm: str,
    slot_assignment: "SubsectionSlotAssignmentResult | None",
    source_pathologies: list[SourcePathology] | None = None,
    was_filtered: bool = False,
    payload_surface: "PayloadSurface | None" = None,
    payload_completeness: "PayloadCompletenessWitness | None" = None,
    subsection_replace_preparation: "SubsectionReplacePreparationFrame | None" = None,
    subsection_replace_preparation_failure: (
        "SubsectionReplacePreparationFailure | None"
    ) = None,
) -> ElaboratedGroup:
    """Build the Finland-local elaboration carrier from Stage-2 outputs."""
    return ElaboratedGroup(
        muutos_ir=muutos_ir,
        cross_ir=cross_ir,
        group_ops=tuple(group_ops),
        remapped_target_norm=remapped_target_norm,
        slot_assignment=slot_assignment,
        source_pathologies=tuple(source_pathologies or []),
        was_filtered=was_filtered,
        payload_surface=payload_surface,
        payload_completeness=payload_completeness,
        subsection_replace_preparation=subsection_replace_preparation,
        subsection_replace_preparation_failure=subsection_replace_preparation_failure,
    )
