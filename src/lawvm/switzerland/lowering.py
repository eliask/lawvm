"""Lower an admitted Swiss occurrence to closed expression-local operations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.cross_language_admission import CHAdmittedEffectOccurrence, CHCrossLanguageOperationAdmission, CHAdmissionDisposition


@dataclass(frozen=True, slots=True)
class CHLoweredExpressionOperation:
    occurrence_id: str
    expression_id: str
    candidate_id: str
    operation: LegalOperation
    migration_event_ids: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False


def lower_admitted_operation(
    admission: CHCrossLanguageOperationAdmission,
) -> tuple[CHLoweredExpressionOperation, ...]:
    """Lower only a fully admitted occurrence; blocked candidates stay evidence."""

    if admission.disposition is not CHAdmissionDisposition.ADMITTED or admission.occurrence is None:
        raise ValueError(f"ch.lower.admission_not_admitted:{admission.disposition.value}")
    occurrence: CHAdmittedEffectOccurrence = admission.occurrence
    candidates = {
        candidate.expression.derived_id(): candidate
        for account in admission.accounts
        for candidate in account.ready_candidates
    }
    lowered: list[CHLoweredExpressionOperation] = []
    for sequence, realization in enumerate(occurrence.realizations):
        candidate = candidates.get(realization.expression.derived_id())
        if candidate is None or candidate.payload is None:
            raise ValueError(f"ch.lower.realization_payload_missing:{realization.expression.derived_id()}")
        op_id = leaf_hash(
            "ch_legal_operation",
            {
                "occurrence_id": occurrence.occurrence_id,
                "expression": realization.expression.derived_id(),
                "candidate_id": candidate.candidate_id,
            },
        )
        operation = LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=occurrence.action,
            target=(
                candidate.payload.write_target
                if occurrence.action is StructuralAction.INSERT
                and candidate.payload.write_target is not None
                else occurrence.target_address_for(realization.expression.derived_id())
            ),
            # Repeal carries the quoted source marker as an evidence payload
            # on the candidate/realization, but its legal operation has no
            # replacement node.  The replay seam removes the exact target
            # through the typed REPEAL action.
            payload=(
                None
                if occurrence.action is StructuralAction.REPEAL
                else candidate.payload.ir_node()
            ),
            provenance_tags=(
                "ch.language_local_lowering.v1",
                f"ch.expression:{realization.expression.language.value}",
            ),
            group_id=occurrence.occurrence_id,
            witness_rule_id=(
                "ch.lower.admitted_whole_article_repeal.v1"
                if occurrence.action is StructuralAction.REPEAL
                else "ch.lower.admitted_section_rebirth_compound_insert.v1"
                if candidate.payload.write_target is not None
                and occurrence.action is StructuralAction.INSERT
                else "ch.lower.admitted_whole_article_insert.v1"
                if occurrence.action is StructuralAction.INSERT
                else "ch.lower.admitted_whole_article_replace.v1"
            ),
            raw_text=candidate.clause.text,
        )
        lowered.append(
            CHLoweredExpressionOperation(
                occurrence_id=occurrence.occurrence_id,
                expression_id=realization.expression.derived_id(),
                candidate_id=candidate.candidate_id,
                operation=operation,
                migration_event_ids=tuple(
                    witness.event.event_id for witness in candidate.payload.migration_witnesses
                ),
            )
        )
    return tuple(lowered)


__all__ = ["CHLoweredExpressionOperation", "lower_admitted_operation"]
