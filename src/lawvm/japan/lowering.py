"""Lower validated Japanese amendment AST nodes to the core operation waist."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.insert_order import InsertOrder
from lawvm.core.operation_group import OperationGroup, OperationGroupMember
from lawvm.core.provenance import MigrationEvent, OperationSource, SourceAnchor
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.amendment_ast import (
    JPAmendmentClause,
    JPInsertedProvisionPayload,
    JPMigrationPayload,
    JPMovePayload,
    JPRangeMigrationPayload,
    JPRepealPayload,
    JPStructuredReplacementPayload,
    JPStructuralReference,
    JPSupplementaryRootCompoundPayload,
)
from lawvm.japan.commencement import (
    JPTemporalAssessment,
    temporal_admitted_for_operation,
    temporal_effective_date_for_operation,
)
from lawvm.japan.temporal_event import (
    JPTemporalEventAdmission,
    admit_japan_temporal_event,
)
from lawvm.japan.temporal_join import JPTemporalDependencyJoin
from lawvm.japan.house_text import JPHouseManifestation
from lawvm.japan.range_expansion import (
    JPRangeExpansionProof,
    qualify_japan_range_expansion,
)
from lawvm.japan.target_resolution import JPQuoteResolution


@dataclass(frozen=True, slots=True)
class JPLoweredClause:
    clause_id: str
    operation: LegalOperation | None
    temporal: JPTemporalAssessment
    source_anchor: SourceAnchor | None
    operation_group: OperationGroup | None = None
    migration_events: tuple[MigrationEvent, ...] = ()
    range_expansion: JPRangeExpansionProof | None = None
    temporal_event: JPTemporalEventAdmission | None = None


@dataclass(frozen=True, slots=True)
class _JPSourceAnchorResolution:
    anchor: SourceAnchor | None
    residuals: tuple[Residual, ...]


def lower_exact_quote_clause(
    manifestation: JPHouseManifestation,
    clause: JPAmendmentClause,
    resolution: JPQuoteResolution,
    temporal: JPTemporalAssessment,
    *,
    target_statute_id: str,
    amending_statute_id: str,
    amending_title: str = "",
    dependency_assessment: JPTemporalAssessment | None = None,
    dependency_join: JPTemporalDependencyJoin | None = None,
) -> StageResult[JPLoweredClause]:
    """Create one candidate ``TEXT_PATCH`` only after exact target proof."""

    residuals: list[Residual] = []
    operation_effective_date = temporal_effective_date_for_operation(temporal)
    source_resolution = _resolve_source_anchor(manifestation, clause)
    residuals.extend(source_resolution.residuals)
    source_anchor = source_resolution.anchor
    operation: LegalOperation | None = None
    operation_group: OperationGroup | None = None
    if resolution.status not in {"resolved", "resolved_group"} or (
        resolution.status == "resolved" and resolution.target_address is None
    ):
        residuals.append(
            Residual(
                kind="japan_lowering_target_not_admitted",
                reason="target resolution did not prove one or more quoted occurrences",
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text=clause.surface_text,
                blocking=True,
            )
        )
    elif resolution.status == "resolved_group":
        matched = tuple(
            candidate
            for candidate in resolution.candidates
            if candidate.text_path is not None and candidate.occurrence_count == 1
        )
        if len(matched) < 2:
            residuals.append(
                Residual(
                    kind="japan_lowering_target_group_not_admitted",
                    reason=(
                        "group target resolution did not retain at least two "
                        "unique typed quote occurrences"
                    ),
                    scope=clause.clause_id,
                    source_unit_id=clause.source_unit_id,
                    text=clause.surface_text,
                    blocking=True,
                )
            )
        else:
            group_id = f"jp-group:{clause.clause_id}:quote"
            source = OperationSource(
                statute_id=amending_statute_id,
                title=amending_title,
                effective=(
                    operation_effective_date.isoformat()
                    if operation_effective_date is not None
                    else ""
                ),
                raw_text=clause.surface_text,
                source_anchor=source_anchor,
            )
            operation_group = OperationGroup(
                group_id=group_id,
                members=tuple(
                    OperationGroupMember(
                        operation=LegalOperation(
                            op_id=f"{group_id}:{ordinal}",
                            sequence=ordinal,
                            action=StructuralAction.TEXT_PATCH,
                            target=LegalAddress(
                                path=candidate.text_path or (),
                                root=candidate.root,
                            ),
                            source=source,
                            group_id=group_id,
                            text_patch=TextPatchSpec(
                                kind=TextPatchKindEnum.REPLACE,
                                selector=TextSelector(
                                    match_text=(
                                        candidate.matched_text
                                        or clause.old_text.text
                                    ),
                                    occurrence=0,
                                ),
                                replacement=clause.new_text.text,
                            ),
                            provenance_tags=(
                                "japan.exact_quote_replace.v1",
                                resolution.scope_rule_id,
                                *(
                                    (candidate.match_rule_id,)
                                    if candidate.match_rule_id is not None
                                    else ()
                                ),
                            ),
                            witness_rule_id="japan.lower.exact_quote_group.v1",
                            raw_text=clause.surface_text,
                        ),
                        ordinal=ordinal,
                    )
                    for ordinal, candidate in enumerate(matched)
                ),
            )
    else:
        target_address = resolution.target_address
        if target_address is None:
            raise ValueError(
                "japan.lower.exact_quote_target_missing_after_resolution"
            )
        operation = LegalOperation(
            op_id=f"jp-op:{clause.clause_id}",
            sequence=0,
            action=StructuralAction.TEXT_PATCH,
            target=target_address,
            source=OperationSource(
                statute_id=amending_statute_id,
                title=amending_title,
                effective=(
                    operation_effective_date.isoformat()
                    if operation_effective_date is not None
                    else ""
                ),
                raw_text=clause.surface_text,
                source_anchor=source_anchor,
            ),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(
                    match_text=resolution.matched_text or clause.old_text.text,
                    occurrence=0,
                ),
                replacement=clause.new_text.text,
            ),
            provenance_tags=(
                "japan.exact_quote_replace.v1",
                *(
                    (resolution.match_rule_id,)
                    if resolution.match_rule_id is not None
                    else ()
                ),
            ),
            witness_rule_id="japan.lower.exact_quote_replace.v1",
            raw_text=clause.surface_text,
        )

    if (operation is not None or operation_group is not None) and not temporal_admitted_for_operation(temporal):
        residuals.append(
            Residual(
                kind="japan_lowering_temporal_not_admitted",
                reason=(
                    "operation is a coordinate-qualified body candidate; "
                    "commencement source proof is still pending"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text=temporal.rule.source_text,
                blocking=True,
            )
        )

    temporal_event: JPTemporalEventAdmission | None = None
    temporal_operation_id = (
        operation.op_id
        if operation is not None
        else operation_group.group_id
        if operation_group is not None
        else None
    )
    if temporal_operation_id is not None and not residuals and temporal_admitted_for_operation(temporal):
        event_result = admit_japan_temporal_event(
            temporal,
            operation_id=temporal_operation_id,
            target_statute_id=target_statute_id,
            source_statute_id=amending_statute_id,
            event_id=f"jp-event:{clause.clause_id}",
            source_title=amending_title,
            dependency_assessment=dependency_assessment,
            dependency_join=dependency_join,
        )
        residuals.extend(event_result.residuals)
        if event_result.value is not None:
            temporal_event = event_result.value

    value = JPLoweredClause(
        clause_id=clause.clause_id,
        operation=operation,
        temporal=temporal,
        source_anchor=source_anchor,
        operation_group=operation_group,
        temporal_event=temporal_event,
    )
    return StageResult(
        value=value,
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_lowered_quote_clauses",
            total=1,
            owned=1
            if (operation is not None or operation_group is not None) and not residuals
            else 0,
            residual=1 if residuals else 0,
            totality_claimed=True,
        ),
    )


def lower_japanese_clause(
    manifestation: JPHouseManifestation,
    clause: JPAmendmentClause,
    resolution: JPQuoteResolution,
    temporal: JPTemporalAssessment,
    *,
    target_statute_id: str,
    amending_statute_id: str,
    amending_title: str = "",
    source_statute: IRStatute | None = None,
    dependency_assessment: JPTemporalAssessment | None = None,
    dependency_join: JPTemporalDependencyJoin | None = None,
) -> StageResult[JPLoweredClause]:
    """Lower one admitted structural family through the same semantic waist."""
    if clause.family == "exact_quote" or clause.action == "text_replace":
        return lower_exact_quote_clause(
            manifestation,
            clause,
            resolution,
            temporal,
            target_statute_id=target_statute_id,
            amending_statute_id=amending_statute_id,
            amending_title=amending_title,
            dependency_assessment=dependency_assessment,
            dependency_join=dependency_join,
        )
    residuals: list[Residual] = []
    source_resolution = _resolve_source_anchor(manifestation, clause)
    residuals.extend(source_resolution.residuals)
    source_anchor = source_resolution.anchor
    if resolution.status != "resolved" or resolution.target_address is None:
        residuals.append(
            Residual(
                kind="japan_lowering_target_not_admitted",
                reason="structural target resolution did not prove one target",
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text=clause.surface_text,
                blocking=True,
            )
        )
    operation: LegalOperation | None = None
    operation_group: OperationGroup | None = None
    migration_events: tuple[MigrationEvent, ...] = ()
    range_expansion: JPRangeExpansionProof | None = None
    temporal_event: JPTemporalEventAdmission | None = None
    target_address = resolution.target_address
    if not residuals and target_address is None:
        residuals.append(
            Residual(
                kind="japan_lowering_target_not_admitted",
                reason="resolved target carried no legal address",
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text=clause.surface_text,
                blocking=True,
            )
        )
    if not residuals and target_address is not None:
        payload = clause.payload
        if clause.action == "repeal" and isinstance(payload, JPRepealPayload):
            operation = LegalOperation(
                op_id=f"jp-op:{clause.clause_id}",
                sequence=0,
                action=StructuralAction.REPEAL,
                target=target_address,
                source=_operation_source(
                    temporal, amending_statute_id, amending_title, clause, source_anchor
                ),
                provenance_tags=("japan.repeal.v1",),
                witness_rule_id="japan.lower.repeal.v1",
                raw_text=clause.surface_text,
            )
        elif clause.action == "replace" and isinstance(
            payload, JPStructuredReplacementPayload
        ):
            operation = LegalOperation(
                op_id=f"jp-op:{clause.clause_id}",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=target_address,
                payload=_payload_node(payload.kind, payload.label, payload.text),
                source=_operation_source(
                    temporal, amending_statute_id, amending_title, clause, source_anchor
                ),
                provenance_tags=("japan.structured_replace.v1",),
                witness_rule_id="japan.lower.structured_replace.v1",
                raw_text=clause.surface_text,
            )
        elif clause.action == "insert" and isinstance(
            payload, JPInsertedProvisionPayload
        ):
            if clause.anchor_relation not in {"before", "after", "sorted_family"}:
                residuals.append(
                    Residual(
                        kind="japan_lowering_insert_order_unresolved",
                        reason=(
                            "the source insert relation is not one of the typed "
                            "before/after anchor relations"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
            if residuals:
                operation = None
            else:
                if clause.anchor_relation == "sorted_family":
                    insert_target = LegalAddress(
                        path=target_address.path + ((payload.kind, payload.label),),
                        root=target_address.root,
                    )
                    anchor = None
                    insert_order = InsertOrder.SORTED_FAMILY
                else:
                    insert_target = LegalAddress(
                        path=target_address.path[:-1]
                        + ((payload.kind, payload.label),),
                        root=target_address.root,
                    )
                    anchor = resolution.target_address
                    insert_order = (
                        InsertOrder.BEFORE_ANCHOR
                        if clause.anchor_relation == "before"
                        else InsertOrder.AFTER_ANCHOR
                    )
                operation = LegalOperation(
                    op_id=f"jp-op:{clause.clause_id}",
                    sequence=0,
                    action=StructuralAction.INSERT,
                    target=insert_target,
                    anchor=anchor,
                    insert_order=insert_order,
                    payload=_payload_node(payload.kind, payload.label, payload.text),
                    source=_operation_source(
                        temporal, amending_statute_id, amending_title, clause, source_anchor
                    ),
                    provenance_tags=("japan.insert.v1",),
                    witness_rule_id="japan.lower.insert.v1",
                    raw_text=clause.surface_text,
                )
        elif clause.action == "renumber" and isinstance(payload, JPMigrationPayload):
            if not _reference_root_matches(payload.from_path, target_address.root) or not _reference_root_matches(
                payload.to_path, target_address.root
            ):
                residuals.append(
                    Residual(
                        kind="japan_lowering_renumber_root_mismatch",
                        reason=(
                            "renumber source and destination must remain in the "
                            "same explicit address compartment"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
            else:
                destination = _address_from_refs(
                    payload.to_path, root=target_address.root
                )
                operation = LegalOperation(
                    op_id=f"jp-op:{clause.clause_id}",
                    sequence=0,
                    action=StructuralAction.RENUMBER,
                    target=target_address,
                    destination=destination,
                    source=_operation_source(
                        temporal,
                        amending_statute_id,
                        amending_title,
                        clause,
                        source_anchor,
                    ),
                    provenance_tags=("japan.renumber.v1",),
                    witness_rule_id="japan.lower.renumber.v1",
                    raw_text=clause.surface_text,
                )
                migration_events = (
                    MigrationEvent(
                        event_id=f"jp-migration:{clause.clause_id}",
                        kind="renumber",
                        from_address=target_address,
                        to_address=destination,
                        effective=operation.source.effective if operation.source else "",
                        source_statute=amending_statute_id,
                        witness=clause.source_span,
                    ),
                )
        elif clause.action == "move" and isinstance(payload, JPMovePayload):
            destination_parent = resolution.destination_address
            if destination_parent is None:
                residuals.append(
                    Residual(
                        kind="japan_lowering_move_destination_not_admitted",
                        reason=(
                            "move lowering requires one resolved destination "
                            "parent address"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
            elif (
                destination_parent.path == target_address.path[:-1]
                and destination_parent.root == target_address.root
            ):
                residuals.append(
                    Residual(
                        kind="japan_lowering_move_same_parent",
                        reason=(
                            "a same-parent move is a relabel/renumber family, "
                            "not a cross-parent relocation"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
            else:
                operation = LegalOperation(
                    op_id=f"jp-op:{clause.clause_id}",
                    sequence=0,
                    action=StructuralAction.MOVE,
                    target=target_address,
                    destination=destination_parent,
                    source=_operation_source(
                        temporal, amending_statute_id, amending_title, clause, source_anchor
                    ),
                    provenance_tags=("japan.move.v1",),
                    witness_rule_id="japan.lower.move.v1",
                    raw_text=clause.surface_text,
                )
                moved_destination = LegalAddress(
                    path=destination_parent.path + target_address.path[-1:],
                    root=destination_parent.root,
                )
                migration_events = (
                    MigrationEvent(
                        event_id=f"jp-migration:{clause.clause_id}",
                        kind="move",
                        from_address=target_address,
                        to_address=moved_destination,
                        effective=operation.source.effective if operation.source else "",
                        source_statute=amending_statute_id,
                        witness=clause.source_span,
                    ),
                )
        elif clause.action == "range_shift" and isinstance(
            payload, JPRangeMigrationPayload
        ):
            if source_statute is not None:
                expansion = qualify_japan_range_expansion(
                    source_statute, clause, resolution
                )
                range_expansion = expansion.value
                residuals.extend(expansion.residuals)
                if (
                    range_expansion is not None
                    and range_expansion.status == "eligible"
                    and not expansion.residuals
                ):
                    spec = RangeMigrationSpec(
                        steps=tuple(
                            RangeMigrationStep(
                                source=step.source_address,
                                destination=step.destination_address,
                            )
                            for step in range_expansion.steps
                        )
                    )
                    operation = LegalOperation(
                        op_id=f"jp-op:{clause.clause_id}",
                        sequence=0,
                        action=StructuralAction.RENUMBER,
                        target=spec.steps[0].source,
                        destination=spec.steps[0].destination,
                        range_migration=spec,
                        source=_operation_source(
                            temporal,
                            amending_statute_id,
                            amending_title,
                            clause,
                            source_anchor,
                        ),
                        provenance_tags=("japan.range_shift.v1",),
                        witness_rule_id="japan.lower.range_shift.v1",
                        raw_text=clause.surface_text,
                    )
                    migration_events = tuple(
                        MigrationEvent(
                            event_id=f"jp-migration:{clause.clause_id}:{index}",
                            kind="renumber",
                            from_address=step.source_address,
                            to_address=step.destination_address,
                            effective=(
                                operation.source.effective
                                if operation.source is not None
                                else ""
                            ),
                            source_statute=amending_statute_id,
                            witness=clause.source_span,
                        )
                        for index, step in enumerate(range_expansion.steps)
                    )
            else:
                residuals.append(
                    Residual(
                        kind="japan_range_expansion_snapshot_missing",
                        reason=(
                            "range expansion observation requires the exact source "
                            "statute snapshot; lowering retains the candidate"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
            if operation is None and not any(
                residual.kind.startswith("japan_range_expansion_")
                or residual.kind == "japan_range_expansion_snapshot_missing"
                for residual in residuals
            ):
                residuals.append(
                    Residual(
                        kind="japan_lowering_range_expansion_not_admitted",
                        reason=(
                            "the typed range proof did not admit an atomic same-parent "
                            "migration operation"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
        elif clause.action == "supplementary_root_compound" and isinstance(
            payload, JPSupplementaryRootCompoundPayload
        ):
            compound_target = resolution.compound_target
            if compound_target is None:
                residuals.append(
                    Residual(
                        kind="japan_lowering_supplementary_root_compound_group_unresolved",
                        reason=(
                            "the compound clause requires the exact current-root, "
                            "number, heading and insertion slots from target resolution"
                        ),
                        scope=clause.clause_id,
                        source_unit_id=clause.source_unit_id,
                        char_start=clause.source_span.char_start,
                        char_end=clause.source_span.char_end,
                        text=clause.surface_text,
                        blocking=True,
                    )
                )
            else:
                group_id = f"jp-group:{clause.clause_id}"
                source = _operation_source(
                    temporal,
                    amending_statute_id,
                    amending_title,
                    clause,
                    source_anchor,
                )
                operation_group = OperationGroup(
                    group_id=group_id,
                    members=(
                        OperationGroupMember(
                            operation=LegalOperation(
                                op_id=f"{group_id}:number",
                                sequence=0,
                                action=StructuralAction.REPLACE,
                                target=compound_target.number_address,
                                payload=_payload_node("num", "", "１"),
                                source=source,
                                group_id=group_id,
                                provenance_tags=(
                                    "japan.supplementary_root_compound.number.v1",
                                ),
                                witness_rule_id=(
                                    "japan.lower.supplementary_root_compound.v1"
                                ),
                                raw_text=clause.surface_text,
                            ),
                            ordinal=0,
                        ),
                        OperationGroupMember(
                            operation=LegalOperation(
                                op_id=f"{group_id}:inline-heading",
                                sequence=1,
                                action=StructuralAction.INSERT,
                                target=compound_target.heading_address,
                                insert_order=InsertOrder.SORTED_FAMILY,
                                payload=_payload_node(
                                    "heading", "", payload.inline_heading_text
                                ),
                                source=source,
                                group_id=group_id,
                                provenance_tags=(
                                    "japan.supplementary_root_compound.heading.v1",
                                ),
                                witness_rule_id=(
                                    "japan.lower.supplementary_root_compound.v1"
                                ),
                                raw_text=clause.surface_text,
                            ),
                            ordinal=1,
                        ),
                        OperationGroupMember(
                            operation=LegalOperation(
                                op_id=f"{group_id}:paragraph-2",
                                sequence=2,
                                action=StructuralAction.INSERT,
                                target=compound_target.inserted_paragraph_address,
                                anchor=compound_target.paragraph_address,
                                insert_order=InsertOrder.AFTER_ANCHOR,
                                payload=_payload_node(
                                    payload.inserted_payload.kind,
                                    payload.inserted_payload.label,
                                    payload.inserted_payload.text,
                                ),
                                source=source,
                                group_id=group_id,
                                provenance_tags=(
                                    "japan.supplementary_root_compound.insert.v1",
                                ),
                                witness_rule_id=(
                                    "japan.lower.supplementary_root_compound.v1"
                                ),
                                raw_text=clause.surface_text,
                            ),
                            ordinal=2,
                        ),
                    ),
                )
        else:
            residuals.append(
                Residual(
                    kind="japan_lowering_payload_untyped",
                    reason="recognized family did not carry its typed payload variant",
                    scope=clause.clause_id,
                    source_unit_id=clause.source_unit_id,
                    text=clause.surface_text,
                    blocking=True,
                )
            )
    if not temporal_admitted_for_operation(temporal):
        residuals.append(
            Residual(
                kind="japan_lowering_temporal_not_admitted",
                reason="structural operation lacks an admitted commencement proof",
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                text=temporal.rule.source_text,
                blocking=True,
            )
        )
    temporal_operation_id = (
        operation.op_id
        if operation is not None
        else operation_group.group_id
        if operation_group is not None
        else None
    )
    if temporal_operation_id is not None and not residuals and temporal_admitted_for_operation(temporal):
        event_result = admit_japan_temporal_event(
            temporal,
            operation_id=temporal_operation_id,
            target_statute_id=target_statute_id,
            source_statute_id=amending_statute_id,
            event_id=f"jp-event:{clause.clause_id}",
            source_title=amending_title,
            dependency_assessment=dependency_assessment,
            dependency_join=dependency_join,
        )
        residuals.extend(event_result.residuals)
        if event_result.value is not None:
            temporal_event = event_result.value

    return StageResult(
        value=JPLoweredClause(
            clause_id=clause.clause_id,
            operation=operation,
            temporal=temporal,
            source_anchor=source_anchor,
            operation_group=operation_group,
            migration_events=migration_events,
            range_expansion=range_expansion,
            temporal_event=temporal_event,
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_lowered_structural_clauses",
            total=1,
            owned=1
            if (operation is not None or operation_group is not None) and not residuals
            else 0,
            residual=1 if residuals else 0,
            totality_claimed=True,
        ),
    )


def _operation_source(
    temporal: JPTemporalAssessment,
    amending_statute_id: str,
    amending_title: str,
    clause: JPAmendmentClause,
    anchor: SourceAnchor | None,
) -> OperationSource:
    operation_effective_date = temporal_effective_date_for_operation(temporal)
    return OperationSource(
        statute_id=amending_statute_id,
        title=amending_title,
        effective=(
            operation_effective_date.isoformat()
            if operation_effective_date is not None
            else ""
        ),
        raw_text=clause.surface_text,
        source_anchor=anchor,
    )


def _reference_root_matches(
    refs: tuple[JPStructuralReference, ...], expected_root: str | None
) -> bool:
    roots = tuple(dict.fromkeys(reference.root for reference in refs))
    return len(roots) == 1 and roots[0] == expected_root


def _address_from_refs(
    refs: tuple[JPStructuralReference, ...], *, root: str | None = None
) -> LegalAddress:
    reference_roots = tuple(dict.fromkeys(reference.root for reference in refs))
    if "unresolved" in reference_roots or len(reference_roots) > 1:
        raise ValueError(
            "Japan structural references do not carry one resolved address root"
        )
    inferred_root = reference_roots[0] if reference_roots else None
    if root is not None and inferred_root is not None and root != inferred_root:
        raise ValueError(
            "Japan structural reference root conflicts with the resolved target root"
        )
    effective_root = root if root is not None else inferred_root
    path: list[tuple[str, str]] = []
    for reference in refs:
        level = reference.level
        label = reference.label
        kind = {
            "part": "part",
            "chapter": "chapter",
            "division": "division",
        "subdivision": "subdivision",
        "subdivision_item": "hcontainer",
        "appendix_table": "table",
        "appendix_figure": "appendix",
        "appendix_document": "appendix",
        "article": "section",
            "paragraph": "subsection",
            "item": "item",
        }.get(level)
        if kind is None:
            raise ValueError(f"unsupported Japan structural reference level: {level!r}")
        path.append((kind, label))
    return LegalAddress(path=tuple(path), root=effective_root)


def _payload_node(kind: str, label: str, text: str) -> IRNode:
    kind_map = {
        "num": IRNodeKind.NUM,
        "heading": IRNodeKind.HEADING,
        "part": IRNodeKind.PART,
        "chapter": IRNodeKind.CHAPTER,
        "division": IRNodeKind.DIVISION,
        "subdivision": IRNodeKind.SUBDIVISION,
        "table": IRNodeKind.TABLE,
        "appendix": IRNodeKind.APPENDIX,
        "section": IRNodeKind.SECTION,
        "subsection": IRNodeKind.SUBSECTION,
        "item": IRNodeKind.ITEM,
        "hcontainer": IRNodeKind.HCONTAINER,
    }
    node_kind = kind_map.get(kind)
    if node_kind is None:
        raise ValueError(f"unsupported Japan payload kind: {kind!r}")
    return IRNode(kind=node_kind, label=label, text=text)


def _source_anchor(
    manifestation: JPHouseManifestation,
    span: tuple[int, int] | None,
) -> SourceAnchor | None:
    if span is None:
        return None
    start, end = span
    payload = manifestation.raw_bytes[start:end]
    if not payload:
        return None
    return SourceAnchor(
        source_artifact_id=manifestation.artifact_id,
        byte_offset=start,
        byte_len=len(payload),
        quote_hash="sha256:" + hashlib.sha256(payload).hexdigest(),
    )


def _resolve_source_anchor(
    manifestation: JPHouseManifestation, clause: JPAmendmentClause
) -> _JPSourceAnchorResolution:
    """Bind a clause to its decoded span before considering a legacy fallback.

    The decoded span is the canonical coordinate seam.  Searching the raw
    response for cleaned text is retained only as an explicitly residualized
    compatibility fallback for malformed/legacy artifacts; it cannot silently
    turn an inexact source map into replay authority.
    """
    byte_span = manifestation.byte_span(
        clause.source_span.char_start, clause.source_span.char_end
    )
    if byte_span is not None:
        return _JPSourceAnchorResolution(
            anchor=_source_anchor(manifestation, byte_span), residuals=()
        )
    fallback = manifestation.exact_text_byte_span(clause.surface_text)
    if fallback is not None:
        return _JPSourceAnchorResolution(
            anchor=_source_anchor(manifestation, fallback),
            residuals=(
                Residual(
                    kind="japan_source_anchor_coordinate_unresolved",
                    reason=(
                        "the source map did not prove the clause span; a unique "
                        "cleaned-text byte match is retained only as a compatibility witness"
                    ),
                    scope=clause.clause_id,
                    source_unit_id=clause.source_unit_id,
                    char_start=clause.source_span.char_start,
                    char_end=clause.source_span.char_end,
                    text=clause.surface_text,
                    blocking=True,
                ),
            ),
        )
    return _JPSourceAnchorResolution(
        anchor=None,
        residuals=(
            Residual(
                kind="japan_source_anchor_unavailable",
                reason=(
                    "the clause span has no exact raw-byte map and its cleaned "
                    "text is not one unique contiguous byte span"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                char_start=clause.source_span.char_start,
                char_end=clause.source_span.char_end,
                text=clause.surface_text,
                blocking=True,
            ),
        ),
    )


__all__ = [
    "JPLoweredClause",
    "lower_exact_quote_clause",
    "lower_japanese_clause",
]
