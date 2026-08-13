"""Finland projection into core effect-lifecycle carriers."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Sequence

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectLifecycleEventKind,
    EffectRef,
    EffectRelation,
    EffectRelationKind,
    EffectRelationTargetResolution,
    SourceInstrumentRef,
    SourceProvisionRef,
    append_unique_effect_lifecycle_event,
    append_unique_effect_ref,
    append_unique_effect_relation,
    merge_unique_effect_lifecycle_events,
    merge_unique_effect_refs,
    merge_unique_effect_relations,
)
from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
from lawvm.core.mutation_events import (
    MutationEvent,
    build_mutation_event_path_set_report,
)
from lawvm.core.phase_result import Finding
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.semantic_types import is_text_patch_delete
from lawvm.core.stage_result import StageResult
from lawvm.core.temporal import TemporalEvent
from lawvm.finland.effect_lifecycle_signals import (
    CrossActCommencementCandidate,
    CrossActCommencementDisposition,
    CrossActCommencementDispositionReason,
    CrossActCommencementProofFacts,
    EffectLifecycleOverride,
    EffectRelationSignal,
)
from lawvm.finland.effective_date_authority import (
    FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import OpType, ResolvedOp, ScopeConfidence
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
)


@dataclass(frozen=True, slots=True)
class FinlandEffectLifecycleProjection:
    """Named result of the FI effect-lifecycle evidence projection.

    The three lanes are kept explicit at the phase boundary.  ``__iter__``
    and integer ``__getitem__`` retain the historical unpacking/indexing
    compatibility while callers migrate to the named fields.
    """

    source_effects: tuple[EffectRef, ...]
    relations: tuple[EffectRelation, ...]
    lifecycle_events: tuple[EffectLifecycleEvent, ...]

    def __iter__(self) -> Iterator[object]:
        yield self.source_effects
        yield self.relations
        yield self.lifecycle_events

    def __len__(self) -> int:
        return 3

    def __getitem__(self, index: int) -> object:
        values = (self.source_effects, self.relations, self.lifecycle_events)
        return values[index]


def _typed_override_rows(
    lifecycle_overrides: Sequence[EffectLifecycleOverride],
) -> tuple[EffectLifecycleOverride, ...]:
    rows: list[EffectLifecycleOverride] = []
    for row in lifecycle_overrides:
        if not isinstance(row, EffectLifecycleOverride):
            raise TypeError("lifecycle_overrides must contain EffectLifecycleOverride rows")
        rows.append(row)
    return tuple(rows)


def _typed_relation_signals(
    relation_signals: Sequence[EffectRelationSignal],
) -> tuple[EffectRelationSignal, ...]:
    rows: list[EffectRelationSignal] = []
    for row in relation_signals:
        if not isinstance(row, EffectRelationSignal):
            raise TypeError("relation_signals must contain EffectRelationSignal rows")
        rows.append(row)
    return tuple(rows)


def _typed_legal_operations(
    canonical_ops: Sequence[LegalOperation],
) -> tuple[LegalOperation, ...]:
    rows: list[LegalOperation] = []
    for row in canonical_ops:
        if not isinstance(row, LegalOperation):
            raise TypeError("canonical_ops must contain LegalOperation rows")
        rows.append(row)
    return tuple(rows)


def _typed_temporal_events(
    temporal_events: Sequence[TemporalEvent],
) -> tuple[TemporalEvent, ...]:
    rows: list[TemporalEvent] = []
    for row in temporal_events:
        if not isinstance(row, TemporalEvent):
            raise TypeError("temporal_events must contain TemporalEvent rows")
        rows.append(row)
    return tuple(rows)


def _typed_source_effects(
    source_effects: Sequence[EffectRef],
) -> tuple[EffectRef, ...]:
    rows: list[EffectRef] = []
    for row in source_effects:
        if not isinstance(row, EffectRef):
            raise TypeError("known_source_effects must contain EffectRef rows")
        rows.append(row)
    return tuple(rows)


def _typed_canonical_op_stages(
    canonical_op_stages: Sequence[StageResult[list[ResolvedOp]]],
) -> tuple[StageResult[list[ResolvedOp]], ...]:
    rows: list[StageResult[list[ResolvedOp]]] = []
    for stage in canonical_op_stages:
        _resolved_ops_from_stage(stage)
        rows.append(stage)
    return tuple(rows)


def _resolved_ops_from_stage(
    stage: StageResult[list[ResolvedOp]],
) -> tuple[ResolvedOp, ...]:
    if type(stage) is not StageResult:
        raise TypeError(
            "canonical_op_stages must contain exact StageResult rows"
        )
    value = stage.value
    if type(value) is not list or any(
        type(item) is not ResolvedOp for item in value
    ):
        raise TypeError("canonical-op stage value must be list[ResolvedOp]")
    return tuple(value)


def _typed_mutation_events(
    mutation_events: Sequence[MutationEvent],
) -> tuple[MutationEvent, ...]:
    rows: list[MutationEvent] = []
    for event in mutation_events:
        if type(event) is not MutationEvent:
            raise TypeError(
                "mutation_events must contain exact MutationEvent rows"
            )
        rows.append(event)
    return tuple(rows)


def _source_instrument(source_statute: str, title: str = "") -> SourceInstrumentRef | None:
    source_statute = str(source_statute or "").strip()
    if not source_statute:
        return None
    return SourceInstrumentRef(instrument_id=source_statute, title=str(title or ""))


def _source_witness(
    *,
    source_statute: str,
    title: str = "",
    path: tuple[str, ...] = (),
    rule_id: str,
    text_excerpt: str = "",
) -> SourceProvisionRef | None:
    instrument = _source_instrument(source_statute, title)
    if instrument is None:
        return None
    return SourceProvisionRef(
        instrument=instrument,
        path=path,
        rule_id=rule_id,
        text_excerpt=text_excerpt,
    )


def _relation_id(*parts: object) -> str:
    return "fi-effect-relation:" + ":".join(str(part or "-").replace(" ", "_") for part in parts)


def _lifecycle_id(*parts: object) -> str:
    return "fi-effect-lifecycle:" + ":".join(str(part or "-").replace(" ", "_") for part in parts)


def _effect_ref_for_temporal_event(
    event: TemporalEvent,
    *,
    target_statute: str,
    source_effects: Sequence[EffectRef] = (),
    effect_id: str | None = None,
) -> EffectRef | None:
    source = event.source
    if source is None or not source.statute_id:
        return None
    matched = _matching_operation_effect_for_temporal_event(event, source_effects)
    if matched is not None:
        return matched
    instrument = SourceInstrumentRef.from_operation_source(source)
    witness = SourceProvisionRef(
        instrument=instrument,
        path=(str(event.group_id or event.event_id),),
        span_id=event.event_id,
        text_excerpt=source.raw_text,
        rule_id="fi.temporal_event.lifecycle_projection",
    )
    return EffectRef(
        effect_id=effect_id or f"fi-effect:{source.statute_id}:{event.group_id or event.event_id}",
        source_instrument=instrument,
        target_statute=event.scope.target_statute or target_statute,
        target_address=event.scope.exact_addresses[0] if len(event.scope.exact_addresses) == 1 else None,
        projection_group_id=str(event.group_id or ""),
        source_provision=witness,
    )


def _effect_ref_for_legal_operation(
    op: LegalOperation,
    *,
    target_statute: str,
    effect_id: str | None = None,
) -> EffectRef | None:
    source = op.source
    if source is None or not source.statute_id:
        return None
    instrument = SourceInstrumentRef.from_operation_source(source)
    witness = SourceProvisionRef(
        instrument=instrument,
        path=(op.op_id or str(op.target),),
        span_id=op.op_id,
        text_excerpt=source.raw_text,
        rule_id=_operation_effect_rule_id(op),
    )
    return EffectRef(
        effect_id=effect_id or f"fi-effect:{source.statute_id}:{op.op_id or op.sequence}",
        source_instrument=instrument,
        target_statute=target_statute,
        target_address=op.target,
        projection_group_id=str(op.group_id or ""),
        source_provision=witness,
    )


def _operation_effect_rule_id(op: LegalOperation) -> str:
    if op.action is StructuralAction.REPEAL or is_text_patch_delete(op):
        return "fi.legal_operation.repeal_effect_declaration"
    return "fi.legal_operation.effect_declaration"


def _is_repeal_operation_effect(effect: EffectRef) -> bool:
    return (
        effect.source_provision is not None
        and effect.source_provision.rule_id
        == "fi.legal_operation.repeal_effect_declaration"
    )


def _matching_operation_effect_for_temporal_event(
    event: TemporalEvent,
    source_effects: Sequence[EffectRef],
) -> EffectRef | None:
    source = event.source
    if source is None or not source.statute_id:
        return None
    selector = event.target_operation
    if selector is not None:
        if (
            selector.source_statute != source.statute_id
            or len(event.scope.exact_addresses) != 1
        ):
            return None
        target_address = event.scope.exact_addresses[0]
        selector_matches = tuple(
            effect
            for effect in source_effects
            if (
                effect.source_instrument.instrument_id
                == selector.source_statute
                and effect.source_provision is not None
                and effect.source_provision.span_id
                == selector.operation_id
                and effect.source_provision.rule_id
                in {
                    "fi.legal_operation.effect_declaration",
                    "fi.legal_operation.repeal_effect_declaration",
                }
                and effect.target_address == target_address
            )
        )
        return (
            selector_matches[0]
            if len(selector_matches) == 1
            else None
        )
    span_matches = tuple(
        effect
        for effect in source_effects
        if effect.source_instrument.instrument_id == source.statute_id
        and effect.source_provision is not None
        and effect.source_provision.rule_id == "fi.temporal_event.lifecycle_projection"
        and effect.source_provision.span_id == event.event_id
    )
    if len(span_matches) == 1:
        return span_matches[0]
    if not event.group_id:
        return None
    if len(event.scope.exact_addresses) != 1:
        return None
    target_address = event.scope.exact_addresses[0]
    matches = tuple(
        effect
        for effect in source_effects
        if effect.source_instrument.instrument_id == source.statute_id
        and effect.projection_group_id == event.group_id
        and effect.target_address == target_address
    )
    if len(matches) != 1:
        return None
    return matches[0]


def _legal_operation_effect_id(op: LegalOperation, *, duplicated_op_key: bool) -> str:
    source = op.source
    if source is None:
        raise ValueError("operation effect identity requires source")
    base_id = str(op.op_id or op.sequence)
    if not duplicated_op_key:
        return f"fi-effect:{source.statute_id}:{base_id}"
    target_key = str(op.target).replace(" ", "_")
    return f"fi-effect:{source.statute_id}:{base_id}:seq-{op.sequence}:target-{target_key}"


def _duplicated_operation_effect_keys(
    canonical_ops: Sequence[LegalOperation],
) -> frozenset[tuple[str, str]]:
    counts: dict[tuple[str, str], int] = {}
    for op in canonical_ops:
        source = op.source
        if source is None or not source.statute_id:
            continue
        key = (source.statute_id, str(op.op_id or op.sequence))
        counts[key] = counts.get(key, 0) + 1
    return frozenset(key for key, count in counts.items() if count > 1)


def _temporal_event_effect_id(event: TemporalEvent, *, duplicated_event_key: bool) -> str:
    source = event.source
    if source is None:
        raise ValueError("temporal effect identity requires source")
    base_id = str(event.group_id or event.event_id)
    if not duplicated_event_key:
        return f"fi-effect:{source.statute_id}:{base_id}"
    if len(event.scope.exact_addresses) == 1:
        target_key = str(event.scope.exact_addresses[0]).replace(" ", "_")
    else:
        target_key = f"scope-{event.scope.target_statute or '-'}"
    return f"fi-effect:{source.statute_id}:{base_id}:event-{event.event_id}:target-{target_key}"


def _duplicated_temporal_effect_keys(
    temporal_events: Sequence[TemporalEvent],
) -> frozenset[tuple[str, str]]:
    counts: dict[tuple[str, str], int] = {}
    for event in temporal_events:
        source = event.source
        if source is None or not source.statute_id:
            continue
        key = (source.statute_id, str(event.group_id or event.event_id))
        counts[key] = counts.get(key, 0) + 1
    return frozenset(key for key, count in counts.items() if count > 1)


def _disambiguate_colliding_effect_ids(ids: Sequence[str | None]) -> tuple[str | None, ...]:
    counts: dict[str, int] = {}
    for effect_id in ids:
        if effect_id is None:
            continue
        counts[effect_id] = counts.get(effect_id, 0) + 1
    ordinals: dict[str, int] = {}
    resolved: list[str | None] = []
    for effect_id in ids:
        if effect_id is None or counts.get(effect_id, 0) == 1:
            resolved.append(effect_id)
            continue
        ordinal = ordinals.get(effect_id, 0) + 1
        ordinals[effect_id] = ordinal
        resolved.append(f"{effect_id}:occ-{ordinal}")
    return tuple(resolved)


def _same_source_effect_claim(left: EffectRef, right: EffectRef) -> bool:
    """Return True when two effect refs name the same source-backed mutation.

    Replay products may already carry an operation effect whose source
    instrument metadata reflects the raw amendment effective date, while compile
    projection derives the same operation after a subsection-level commencement
    override has adjusted contextual metadata.  Those are not two effects: the
    identity-bearing source statute, target, and source-provision witness are the
    same.  Keep true conflicts visible by requiring target and witness equality.
    """
    if left.source_provision is None or right.source_provision is None:
        return False
    left_source = left.source_provision
    right_source = right.source_provision
    return (
        left.source_instrument.instrument_id == right.source_instrument.instrument_id
        and left.target_statute == right.target_statute
        and left.target_address == right.target_address
        and left_source.instrument.instrument_id == right_source.instrument.instrument_id
        and left_source.path == right_source.path
        and left_source.span_id == right_source.span_id
        and left_source.rule_id == right_source.rule_id
        and left_source.text_excerpt == right_source.text_excerpt
    )


def _canonical_operation_effect_for_temporal_projection(
    known_effect: EffectRef,
    *,
    canonical_operation_effects: Sequence[tuple[LegalOperation, EffectRef]],
    temporal_events: Sequence[TemporalEvent],
    target_statute: str,
) -> EffectRef | None:
    """Resolve one temporal projection through its exact event-to-op crosswalk."""

    source_provision = known_effect.source_provision
    if (
        source_provision is None
        or source_provision.rule_id != "fi.temporal_event.lifecycle_projection"
        or not source_provision.span_id
        or known_effect.target_address is None
        or not known_effect.projection_group_id
        or known_effect.target_statute != target_statute
    ):
        return None
    matching_events = tuple(
        event
        for event in temporal_events
        if event.event_id == source_provision.span_id
    )
    if len(matching_events) != 1:
        return None
    event = matching_events[0]
    event_source = event.source
    if (
        event_source is None
        or event_source.statute_id
        != known_effect.source_instrument.instrument_id
        or len(event.scope.exact_addresses) != 1
        or event.scope.exact_addresses[0] != known_effect.target_address
        or (event.scope.target_statute or target_statute) != target_statute
    ):
        return None
    selector = event.target_operation
    if selector is not None:
        if selector.source_statute != event_source.statute_id:
            return None
        matches = tuple(
            operation_effect
            for op, operation_effect in canonical_operation_effects
            if (
                op.source is not None
                and op.source.statute_id == selector.source_statute
                and op.op_id == selector.operation_id
                and op.group_id == event.group_id
                and op.target == event.scope.exact_addresses[0]
            )
        )
    else:
        if event.group_id != known_effect.projection_group_id:
            return None
        matches = tuple(
            operation_effect
            for op, operation_effect in canonical_operation_effects
            if (
                op.source is not None
                and op.source.statute_id == event_source.statute_id
                and op.group_id == event.group_id
                and op.target == event.scope.exact_addresses[0]
            )
        )
    if len(matches) != 1:
        return None
    return matches[0]


def _canonicalized_known_source_effects(
    known_source_effects: Sequence[EffectRef],
    canonical_ops: Sequence[LegalOperation],
    *,
    temporal_events: Sequence[TemporalEvent] = (),
    target_statute: str = "",
) -> tuple[EffectRef, ...]:
    operation_source_by_key: dict[tuple[str, str, LegalAddress | None], tuple[str, str]] = {}
    duplicated_op_keys = _duplicated_operation_effect_keys(canonical_ops)
    operation_effect_ids = _disambiguate_colliding_effect_ids(
        tuple(
            _legal_operation_effect_id(
                op,
                duplicated_op_key=(
                    source is not None
                    and bool(source.statute_id)
                    and (source.statute_id, str(op.op_id or op.sequence)) in duplicated_op_keys
                ),
            )
            if (source := op.source) is not None and source.statute_id
            else None
            for op in canonical_ops
        )
    )
    canonical_operation_effects: list[tuple[LegalOperation, EffectRef]] = []
    for op, effect_id in zip(canonical_ops, operation_effect_ids, strict=True):
        if effect_id is None or op.source is None or not op.source.statute_id:
            continue
        operation_source_by_key[(op.source.statute_id, effect_id, op.target)] = (
            _operation_effect_rule_id(op),
            op.source.raw_text,
        )
        if target_statute:
            operation_effect = _effect_ref_for_legal_operation(
                op,
                target_statute=target_statute,
                effect_id=effect_id,
            )
            if operation_effect is None:
                raise ValueError(
                    "canonical operation effect identity lost its source"
                )
            canonical_operation_effects.append((op, operation_effect))

    canonicalized: list[EffectRef] = []
    for effect in known_source_effects:
        temporal_replacement = _canonical_operation_effect_for_temporal_projection(
            effect,
            canonical_operation_effects=canonical_operation_effects,
            temporal_events=temporal_events,
            target_statute=target_statute,
        )
        if temporal_replacement is not None:
            append_unique_effect_ref(
                canonicalized,
                temporal_replacement,
                subject="canonicalized known Finland source effects",
            )
            continue
        source_provision = effect.source_provision
        operation_source = operation_source_by_key.get(
            (
                effect.source_instrument.instrument_id,
                effect.effect_id,
                effect.target_address,
            )
        )
        rule_id = operation_source[0] if operation_source is not None else None
        source_raw_text = operation_source[1] if operation_source is not None else ""
        if (
            rule_id is None
            or source_provision is None
            or (
                source_provision.rule_id == rule_id
                and (source_provision.text_excerpt or not source_raw_text)
            )
            or source_provision.rule_id not in {
                "fi.legal_operation.effect_declaration",
                "fi.legal_operation.repeal_effect_declaration",
            }
        ):
            append_unique_effect_ref(
                canonicalized,
                effect,
                subject="canonicalized known Finland source effects",
            )
            continue
        replacement_provision = source_provision
        if source_provision.rule_id != rule_id:
            replacement_provision = replace(replacement_provision, rule_id=rule_id)
        if not replacement_provision.text_excerpt and source_raw_text:
            replacement_provision = replace(
                replacement_provision,
                text_excerpt=source_raw_text,
            )
        append_unique_effect_ref(
            canonicalized,
            replace(
                effect,
                source_provision=replacement_provision,
            ),
            subject="canonicalized known Finland source effects",
        )
    return tuple(canonicalized)


def _known_equivalent_effect(
    effect: EffectRef,
    known_source_effects: Sequence[EffectRef],
) -> EffectRef | None:
    for known in known_source_effects:
        if known.effect_id != effect.effect_id:
            continue
        if _same_source_effect_claim(known, effect):
            return known
    return None


def _source_effects_from_ops_and_temporal_events(
    *,
    target_statute: str,
    canonical_ops: Sequence[LegalOperation],
    temporal_events: Sequence[TemporalEvent],
    known_source_effects: Sequence[EffectRef] = (),
) -> tuple[EffectRef, ...]:
    effects: list[EffectRef] = []
    known_effects = tuple(known_source_effects)
    duplicated_op_keys = _duplicated_operation_effect_keys(canonical_ops)
    duplicated_temporal_keys = _duplicated_temporal_effect_keys(temporal_events)
    operation_effect_ids = _disambiguate_colliding_effect_ids(
        tuple(
            _legal_operation_effect_id(
                op,
                duplicated_op_key=(
                    source is not None
                    and bool(source.statute_id)
                    and (source.statute_id, str(op.op_id or op.sequence)) in duplicated_op_keys
                ),
            )
            if (source := op.source) is not None and source.statute_id
            else None
            for op in canonical_ops
        )
    )
    temporal_effect_ids = _disambiguate_colliding_effect_ids(
        tuple(
            _temporal_event_effect_id(
                event,
                duplicated_event_key=(
                    source is not None
                    and bool(source.statute_id)
                    and (source.statute_id, str(event.group_id or event.event_id))
                    in duplicated_temporal_keys
                ),
            )
            if (source := event.source) is not None and source.statute_id
            else None
            for event in temporal_events
        )
    )
    for op, effect_id in zip(canonical_ops, operation_effect_ids, strict=True):
        source = op.source
        effect = _effect_ref_for_legal_operation(
            op,
            target_statute=target_statute,
            effect_id=effect_id if source is not None and source.statute_id else None,
        )
        if effect is not None:
            if _known_equivalent_effect(effect, known_effects) is not None:
                continue
            append_unique_effect_ref(
                effects,
                effect,
                subject="operation-derived source effects",
            )
    for event, effect_id in zip(temporal_events, temporal_effect_ids, strict=True):
        source = event.source
        effect = _effect_ref_for_temporal_event(
            event,
            target_statute=target_statute,
            source_effects=(*known_effects, *effects),
            effect_id=effect_id if source is not None and source.statute_id else None,
        )
        if effect is not None:
            if effect in known_effects:
                continue
            append_unique_effect_ref(
                effects,
                effect,
                subject="temporal-derived source effects",
            )
    return tuple(effects)


def _source_effects_from_composed_pending_signals(
    relation_signals: Sequence[EffectRelationSignal],
    *,
    target_statute: str,
) -> tuple[EffectRef, ...]:
    """Project the source-side effect of a successfully composed pending act."""

    effects: list[EffectRef] = []
    for signal in _typed_relation_signals(relation_signals):
        if (
            signal.signal_kind != "pending_amendment"
            or signal.target_resolution != "target_instrument_resolved"
            or signal.source_finding
            != "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET"
        ):
            continue
        instrument = _source_instrument(signal.source_statute)
        witness = _source_witness(
            source_statute=signal.source_statute,
            path=("routing",),
            rule_id="fi.pending_amendment_composed_effect_declaration",
            text_excerpt=signal.message,
        )
        if instrument is None or witness is None:
            continue
        append_unique_effect_ref(
            effects,
            EffectRef(
                effect_id=(
                    f"fi-effect:{signal.source_statute}:pending_amendment:"
                    f"{signal.target_statute}"
                ),
                source_instrument=instrument,
                target_statute=signal.base_parent_id or target_statute,
                projection_group_id=(
                    f"fi-pending-amendment:{signal.source_statute}:"
                    f"{signal.target_statute}"
                ),
                source_provision=witness,
            ),
            subject="composed pending-amendment source effects",
        )
    return tuple(effects)


def _merge_unique_source_effect_context(
    *lanes: Sequence[EffectRef],
) -> tuple[EffectRef, ...]:
    return merge_unique_effect_refs(
        *lanes,
        subject="Finland effect lifecycle source context",
    )


def _lifecycle_from_temporal_events(
    temporal_events: Sequence[TemporalEvent],
    *,
    target_statute: str,
    source_effects: Sequence[EffectRef] = (),
) -> tuple[EffectLifecycleEvent, ...]:
    lifecycle_events: list[EffectLifecycleEvent] = []
    kind_map: dict[str, EffectLifecycleEventKind] = {
        "commence": "commence_effect",
        "expire": "expire_effect",
        "suspend": "suspend_effect",
        "revive": "revive_effect",
    }
    for event in temporal_events:
        lifecycle_kind = kind_map.get(event.kind)
        if lifecycle_kind is None:
            continue
        effect = _effect_ref_for_temporal_event(
            event,
            target_statute=target_statute,
            source_effects=source_effects,
        )
        if effect is None or effect.source_provision is None:
            continue
        lifecycle_events.append(
            EffectLifecycleEvent(
                lifecycle_event_id=_lifecycle_id(event.event_id),
                kind=lifecycle_kind,
                source_provision=effect.source_provision,
                effect=effect,
                effective=event.effective,
                expires=event.expires,
                temporal_event=event,
                executable=True,
                detail={
                    "projection": "temporal_event",
                    "temporal_event_id": event.event_id,
                },
            )
        )
    return tuple(lifecycle_events)


def _effect_matches_override_scope(effect: EffectRef, row: EffectLifecycleOverride) -> bool:
    if effect.source_instrument.instrument_id != row.target_statute:
        return False
    if row.scope.kind == "instrument":
        return True
    if effect.target_address is None:
        return False
    if row.scope.kind == "address":
        return any(
            _fi_effect_addresses_equal(effect.target_address, address)
            for address in row.scope.addresses
        )
    if row.scope.kind == "section":
        section_labels = set(row.scope.labels)
        return any(
            kind == "section" and _norm_num_token(label) in section_labels
            for kind, label in effect.target_address.path
        )
    if row.scope.kind == "mixed":
        if any(
            _fi_effect_addresses_equal(effect.target_address, address)
            for address in row.scope.addresses
        ):
            return True
        section_labels = set(row.scope.labels)
        return any(
            kind == "section" and _norm_num_token(label) in section_labels
            for kind, label in effect.target_address.path
        )
    return False


def _fi_effect_addresses_equal(
    left: LegalAddress,
    right: LegalAddress,
) -> bool:
    """Compare FI legal/IR address vocabularies without changing identity."""

    return (
        left.special == right.special
        and left.ordinals == right.ordinals
        and left.root == right.root
        and _normalize_receipt_path_for_comparison(left.path)
        == _normalize_receipt_path_for_comparison(right.path)
    )


def _normalized_proof_path(
    path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    return _normalize_receipt_path_for_comparison(path)


def _proof_path_text(
    path: tuple[tuple[str, str], ...],
) -> str:
    return "/".join(
        f"{kind}:{label}" for kind, label in _normalized_proof_path(path)
    )


def _resolved_op_proof_key(op: ResolvedOp) -> str:
    address = op.resolved_target_address
    target = _proof_path_text(address.path) if address is not None else "-"
    return (
        f"{op.resolved_source_statute}:{op.op_id}:"
        f"{op.resolved_action_type.value}:{target}"
    )


def _finding_proof_key(finding: Finding) -> str:
    return (
        f"{finding.source_statute or '-'}:{finding.kind}:"
        f"{finding.role}:{finding.stage}"
    )


def _mutation_event_proof_key(event: MutationEvent) -> str:
    if event.intrinsic_operation_id:
        return event.intrinsic_operation_id
    target = (
        _proof_path_text(event.resolved_target_path)
        if event.resolved_target_path is not None
        else "-"
    )
    return (
        f"{event.source_statute}:{event.op_id}:{event.action}:{target}"
    )


def _legal_operation_proof_key(op: LegalOperation) -> str:
    source_statute = op.source.statute_id if op.source is not None else "-"
    destination = (
        _proof_path_text(op.destination.path)
        if op.destination is not None
        else "-"
    )
    return (
        f"{source_statute}:{op.op_id}:{op.action.value}:"
        f"{_proof_path_text(op.target.path)}->{destination}"
    )


def _renumber_effect_key(
    old_path: tuple[tuple[str, str], ...],
    new_path: tuple[tuple[str, str], ...],
) -> str:
    return f"{_proof_path_text(old_path)}->{_proof_path_text(new_path)}"


def _legal_operation_matches_renumber_effect(
    op: LegalOperation,
    *,
    old_path: tuple[tuple[str, str], ...],
    new_path: tuple[tuple[str, str], ...],
) -> bool:
    destination = op.destination
    return (
        op.action is StructuralAction.RENUMBER
        and destination is not None
        and _normalized_proof_path(op.target.path)
        == _normalized_proof_path(old_path)
        and _normalized_proof_path(destination.path)
        == _normalized_proof_path(new_path)
    )


def _resolved_op_action_matches_legal_operation(
    resolved_op: ResolvedOp,
    legal_op: LegalOperation,
) -> bool:
    action = resolved_op.resolved_action_type
    if action is OpType.INSERT:
        return legal_op.action is StructuralAction.INSERT
    if action is OpType.RENUMBER:
        return legal_op.action is StructuralAction.RENUMBER
    if action is OpType.REPLACE:
        return legal_op.action in {
            StructuralAction.REPLACE,
            StructuralAction.HEADING_REPLACE,
            StructuralAction.TEXT_PATCH,
        } and not is_text_patch_delete(legal_op)
    if action is OpType.REPEAL:
        return (
            legal_op.action is StructuralAction.REPEAL
            or is_text_patch_delete(legal_op)
        )
    return False


def _resolved_op_matches_legal_operation(
    resolved_op: ResolvedOp,
    legal_op: LegalOperation,
) -> bool:
    resolved_address = resolved_op.resolved_target_address
    source_legal_op = resolved_op.op.lo
    return (
        resolved_address is not None
        and source_legal_op is not None
        and resolved_op.op_id == legal_op.op_id
        # AmendmentOp retains the typed LegalOperation it was derived from,
        # except that its shell may still carry the pre-resolution host
        # target.  Replacing only that known-normalized field binds every
        # other semantic field (payload, source, action, destination,
        # applicability, and proof riders) to the final operation.
        and replace(
            source_legal_op,
            target=legal_op.target,
        )
        == legal_op
        and legal_op.source is not None
        and legal_op.source.statute_id
        == resolved_op.resolved_source_statute
        and _resolved_op_action_matches_legal_operation(
            resolved_op,
            legal_op,
        )
        and _fi_effect_addresses_equal(
            resolved_address,
            legal_op.target,
        )
    )


def _mutation_event_matches_resolved_op(
    event: MutationEvent,
    resolved_op: ResolvedOp,
) -> bool:
    address = resolved_op.resolved_target_address
    return (
        address is not None
        and event.source_statute == resolved_op.resolved_source_statute
        and event.op_id == resolved_op.op_id
        and event.action
        == resolved_op.resolved_action_type.value.casefold()
        and event.resolved_target_path is not None
        and _normalized_proof_path(event.resolved_target_path)
        == _normalized_proof_path(address.path)
        and _mutation_event_has_action_footprint(
            event,
            resolved_op,
        )
    )


def _mutation_event_has_action_footprint(
    event: MutationEvent,
    resolved_op: ResolvedOp,
) -> bool:
    address = resolved_op.resolved_target_address
    if address is None:
        return False
    target_path = _normalized_proof_path(address.path)
    path_report = build_mutation_event_path_set_report(
        event,
        (address.path,),
    )
    if not path_report.path_set_invariant_holds:
        return False
    created_paths = {
        _normalized_proof_path(path) for path in event.created_paths
    }
    removed_paths = {
        _normalized_proof_path(path) for path in event.removed_paths
    }
    replaced_paths = {
        _normalized_proof_path(path) for path in event.replaced_paths
    }
    action = resolved_op.resolved_action_type
    if action is OpType.INSERT:
        return target_path in created_paths
    if action is OpType.REPEAL:
        return target_path in removed_paths
    if action is OpType.REPLACE:
        return (
            target_path in replaced_paths
            or (
                target_path in removed_paths
                and target_path in created_paths
            )
        )
    if action is OpType.RENUMBER:
        destination = resolved_op.resolved_destination_address
        if destination is None:
            return False
        destination_path = _normalized_proof_path(destination.path)
        return any(
            _normalized_proof_path(old_path) == target_path
            and _normalized_proof_path(new_path) == destination_path
            for old_path, new_path in event.renumbered_paths
        )
    return False


def authorize_cross_act_commencement_candidate(
    candidate: CrossActCommencementCandidate,
    *,
    target_statute: str,
    canonical_ops: Sequence[LegalOperation],
    canonical_op_stages: Sequence[StageResult[list[ResolvedOp]]] = (),
    mutation_events: Sequence[MutationEvent] = (),
    temporal_events: Sequence[TemporalEvent] = (),
) -> CrossActCommencementDisposition:
    """Validate one banked claim against the complete final operation stream.

    Lifecycle contract for this fail-closed qualification lane (§2.6a):

    * **Bank:** this disposition retains the source-qualified candidate plus
      summary IDs/counts for the stage, final-operation, mutation, effect, and
      temporal rows it inspected. The complete stage, operations, findings,
      receipts, and temporal events remain at their owning pipeline seams; this
      disposition does not persist or certify those full rows.
    * **Stop:** keep execution authorization false if the producer-owned typed
      stage-to-final operation crosswalk is absent, the independent
      source-to-candidate population account is absent, complete lifecycle and
      candidate-set conflict accounts are absent, target scope is untrusted,
      any target-stage finding blocks, any candidate lacks an exact
      payload-bound final-operation identity, or any receipt violates the
      mutation boundary. The proof key is only a summary and deliberately omits
      payload bytes; neither payload evidence nor a stage-to-final crosswalk is
      persisted here. Generated IDs must not be reverse-engineered here. A new
      ontology/schema or another shadow compiler requires review first.
    * **Promote:** only a producer-owned stage-to-final crosswalk plus an
      independent, total source-to-candidate population proof and exact
      one-to-one operation/mutation/effect parity, complete target lifecycle
      reconciliation, trusted scope evidence, and a total cross-candidate
      conflict/precedence account may change the stop facts below; synthetic
      and real-corpus negatives must remain fail-closed.
    * **Replace/delete:** when the canonical compilation waist emits that
      population proof and payload-bound identities directly, delete this
      candidate-only validator and route the retained fixtures through the
      real owner. It remains only by an explicit decision that this is the
      maintained authorization seam.
    """

    if type(candidate) is not CrossActCommencementCandidate:
        raise TypeError(
            "cross-act commencement authorization requires exact candidate"
        )
    canonical_ops = _typed_legal_operations(canonical_ops)
    canonical_op_stages = _typed_canonical_op_stages(
        canonical_op_stages
    )
    mutation_events = _typed_mutation_events(mutation_events)
    temporal_events = _typed_temporal_events(temporal_events)
    change = candidate.change

    target_stages: list[StageResult[list[ResolvedOp]]] = []
    for stage in canonical_op_stages:
        stage_ops = _resolved_ops_from_stage(stage)
        if (
            any(
                op.resolved_source_statute == change.target_statute
                for op in stage_ops
            )
            or any(
                residual.source_unit_id == change.target_statute
                for residual in stage.residuals
            )
            or any(
                finding.source_statute == change.target_statute
                for finding in stage.findings
            )
        ):
            target_stages.append(stage)
    target_stage_ops = tuple(
        op
        for stage in target_stages
        for op in _resolved_ops_from_stage(stage)
    )
    target_stage_source_statutes = tuple(
        sorted(
            {
                op.resolved_source_statute
                for op in target_stage_ops
            }
        )
    )
    target_stage_candidates = target_stage_ops
    target_stage_blocking_findings = tuple(
        finding
        for stage in target_stages
        for finding in stage.findings
        if finding.blocking
    )
    target_stage_blocking_finding_keys = tuple(
        sorted(
            {
                _finding_proof_key(finding)
                for finding in target_stage_blocking_findings
            }
        )
    )
    target_stage_candidate_ids = tuple(
        sorted(
            {
                _resolved_op_proof_key(op)
                for op in target_stage_candidates
            }
        )
    )

    target_final_operation_indices = tuple(
        index
        for index, op in enumerate(canonical_ops)
        if (
            op.source is not None
            and op.source.statute_id == change.target_statute
        )
    )
    target_final_operations = tuple(
        canonical_ops[index] for index in target_final_operation_indices
    )
    untrusted_scope_operation_keys = tuple(
        sorted(
            {
                _legal_operation_proof_key(op)
                for op in target_final_operations
                if (
                    not isinstance(op.scope_confidence, ScopeConfidence)
                    or op.scope_confidence.rung_id == "fallback"
                )
            }
        )
    )
    explained_target_operation_indices: set[int] = set()
    matched_stage_candidate_ids: list[str] = []
    matched_stage_candidate_count = 0
    for resolved_op in target_stage_candidates:
        matching_indices = tuple(
            index
            for index in target_final_operation_indices
            if (
                index not in explained_target_operation_indices
                and _resolved_op_matches_legal_operation(
                    resolved_op,
                    canonical_ops[index],
                )
            )
        )
        if len(matching_indices) != 1:
            continue
        explained_target_operation_indices.add(matching_indices[0])
        matched_stage_candidate_ids.append(
            _resolved_op_proof_key(resolved_op)
        )
        matched_stage_candidate_count += 1

    target_mutation_events = tuple(
        event
        for event in mutation_events
        if event.source_statute == change.target_statute
    )
    target_mutation_event_ids = tuple(
        sorted(
            {
                _mutation_event_proof_key(event)
                for event in target_mutation_events
            }
        )
    )
    failed_mutation_event_ids = tuple(
        sorted(
            {
                _mutation_event_proof_key(event)
                for event in target_mutation_events
                if event.outcome != "applied"
            }
        )
    )
    unmatched_mutation_event_ids = tuple(
        sorted(
            {
                _mutation_event_proof_key(event)
                for event in target_mutation_events
                if not any(
                    _mutation_event_matches_resolved_op(event, resolved_op)
                    for resolved_op in target_stage_ops
                )
            }
        )
    )
    missing_mutation_candidate_ids = tuple(
        sorted(
            {
                _resolved_op_proof_key(resolved_op)
                for resolved_op in target_stage_candidates
                if len(
                    tuple(
                        event
                        for event in target_mutation_events
                        if (
                            event.outcome == "applied"
                            and _mutation_event_matches_resolved_op(
                                event,
                                resolved_op,
                            )
                        )
                    )
                )
                != 1
            }
        )
    )

    required_renumber_effect_count = 0
    required_renumber_effect_keys: list[str] = []
    matched_renumber_effect_count = 0
    matched_renumber_effect_keys: list[str] = []
    for event in target_mutation_events:
        if event.outcome != "applied":
            continue
        for old_path, new_path in event.renumbered_paths:
            required_renumber_effect_count += 1
            renumber_key = _renumber_effect_key(old_path, new_path)
            required_renumber_effect_keys.append(renumber_key)
            matching_indices = tuple(
                index
                for index in target_final_operation_indices
                if _legal_operation_matches_renumber_effect(
                    canonical_ops[index],
                    old_path=old_path,
                    new_path=new_path,
                )
            )
            if len(matching_indices) != 1:
                continue
            explained_target_operation_indices.add(
                matching_indices[0]
            )
            matched_renumber_effect_count += 1
            matched_renumber_effect_keys.append(renumber_key)

    unexplained_target_operation_keys = tuple(
        sorted(
            {
                _legal_operation_proof_key(canonical_ops[index])
                for index in target_final_operation_indices
                if index not in explained_target_operation_indices
            }
        )
    )

    target_temporal_events = tuple(
        event
        for event in temporal_events
        if (
            (
                event.source is not None
                and event.source.statute_id == change.target_statute
            )
            or event.scope.target_statute == change.target_statute
            or (
                event.target_operation is not None
                and event.target_operation.source_statute
                == change.target_statute
            )
        )
    )
    target_temporal_event_ids = tuple(
        sorted({event.event_id for event in target_temporal_events})
    )
    target_temporal_event_kinds = tuple(
        sorted({event.kind for event in target_temporal_events})
    )

    # This partition intentionally covers every canonical operation effect,
    # including repeals. Temporal events are inventoried separately: their
    # lifecycle meaning cannot be inferred from SourceInstrumentRef.effective,
    # and this validator has no complete event-to-operation reconciliation yet.
    derived_effects = _source_effects_from_ops_and_temporal_events(
        target_statute=target_statute,
        canonical_ops=canonical_ops,
        temporal_events=(),
    )
    target_effects = tuple(
        effect
        for effect in derived_effects
        if (
            effect.source_instrument.instrument_id
            == change.target_statute
        )
    )
    expected_default = change.default_effective_date.isoformat()
    default_effects = tuple(
        effect
        for effect in target_effects
        if effect.source_instrument.effective == expected_default
    )
    deviating_effects = tuple(
        effect
        for effect in target_effects
        if effect.source_instrument.effective != expected_default
    )
    exact_target_effects = tuple(
        effect
        for effect in target_effects
        if (
            effect.target_address is not None
            and _fi_effect_addresses_equal(
                effect.target_address,
                change.target_address,
            )
        )
    )
    proof_facts = CrossActCommencementProofFacts(
        canonical_operation_count=len(canonical_ops),
        canonical_stage_count=len(canonical_op_stages),
        target_stage_count=len(target_stages),
        target_stage_source_statutes=(
            target_stage_source_statutes
        ),
        target_stage_coverage_total=sum(
            stage.coverage.total for stage in target_stages
        ),
        target_stage_coverage_owned=sum(
            stage.coverage.owned for stage in target_stages
        ),
        target_stage_coverage_violation=sum(
            stage.coverage.violation for stage in target_stages
        ),
        target_stage_coverage_partition=(
            bool(target_stages)
            and all(
                stage.coverage.is_partition()
                for stage in target_stages
            )
        ),
        target_stage_residual_count=sum(
            len(stage.residuals) for stage in target_stages
        ),
        target_stage_blocking_finding_count=len(
            target_stage_blocking_findings
        ),
        target_stage_blocking_finding_keys=(
            target_stage_blocking_finding_keys
        ),
        target_stage_emitted_count=len(target_stage_ops),
        target_stage_candidate_count=len(target_stage_candidates),
        target_stage_candidate_ids=target_stage_candidate_ids,
        matched_stage_candidate_ids=tuple(
            sorted(set(matched_stage_candidate_ids))
        ),
        # Deliberate stop trigger from the lifecycle contract above. Local
        # agreement cannot flip this bit; only the independent total
        # source-to-candidate population owner may supply that proof.
        target_candidate_population_proved=False,
        # This single-candidate validator cannot prove set-level precedence or
        # absence of a competing date claim from another source instrument.
        target_candidate_set_conflict_account_proved=False,
        target_scope_confidence_proved=(
            bool(target_final_operations)
            and not untrusted_scope_operation_keys
        ),
        untrusted_scope_operation_keys=(
            untrusted_scope_operation_keys
        ),
        # Event IDs/kinds are banked above, but their complete population and
        # exact event-to-operation lifecycle semantics are not yet owned here.
        target_lifecycle_stream_proved=False,
        target_temporal_event_count=len(target_temporal_events),
        target_temporal_event_ids=target_temporal_event_ids,
        target_temporal_event_kinds=target_temporal_event_kinds,
        target_mutation_event_count=len(target_mutation_events),
        target_mutation_event_ids=target_mutation_event_ids,
        failed_mutation_event_ids=failed_mutation_event_ids,
        unmatched_mutation_event_ids=(
            unmatched_mutation_event_ids
        ),
        missing_mutation_candidate_ids=(
            missing_mutation_candidate_ids
        ),
        required_renumber_effect_count=(
            required_renumber_effect_count
        ),
        required_renumber_effect_keys=tuple(
            sorted(set(required_renumber_effect_keys))
        ),
        matched_renumber_effect_count=(
            matched_renumber_effect_count
        ),
        matched_renumber_effect_keys=tuple(
            sorted(set(matched_renumber_effect_keys))
        ),
        unexplained_target_operation_keys=(
            unexplained_target_operation_keys
        ),
        target_effect_ids=tuple(
            sorted(effect.effect_id for effect in target_effects)
        ),
        default_date_effect_ids=tuple(
            sorted(effect.effect_id for effect in default_effects)
        ),
        deviating_effect_ids=tuple(
            sorted(effect.effect_id for effect in deviating_effects)
        ),
        exact_target_effect_ids=tuple(
            sorted(effect.effect_id for effect in exact_target_effects)
        ),
    )
    target_stage_account_complete = (
        len(target_stages) == 1
        and target_stages[0].coverage.unit == "candidate_ops"
        and target_stages[0].coverage.is_partition()
        and target_stages[0].coverage.total
        == len(target_stage_ops) + len(target_stages[0].residuals)
        and target_stages[0].coverage.owned
        == len(target_stage_ops)
        and target_stages[0].coverage.violation
        == len(target_stages[0].residuals)
        and target_stages[0].coverage.benign == 0
        and target_stages[0].coverage.residual == 0
        and not target_stages[0].residuals
    )
    if not target_stages:
        reason_code: CrossActCommencementDispositionReason = (
            "target_stage_absent"
        )
        required_proofs = ("unique_target_canonical_operation_stage",)
    elif (
        len(target_stages) != 1
        or target_stage_source_statutes
        != (change.target_statute,)
        or len(target_stage_candidate_ids)
        != len(target_stage_candidates)
    ):
        reason_code = "target_stage_ambiguous"
        required_proofs = (
            "unique_source_pure_target_canonical_operation_stage",
        )
    elif not target_stage_account_complete:
        reason_code = "target_stage_account_incomplete"
        required_proofs = (
            "complete_target_candidate_operation_partition",
        )
    elif target_stage_blocking_findings:
        reason_code = "target_stage_blocking_finding"
        required_proofs = ("blocking_target_stage_findings_resolved",)
    elif (
        matched_stage_candidate_count
        != len(target_stage_candidates)
        or proof_facts.matched_stage_candidate_ids
        != proof_facts.target_stage_candidate_ids
    ):
        reason_code = "target_stage_candidate_unmatched"
        required_proofs = (
            "injective_target_candidate_to_final_operation_match",
        )
    elif (
        failed_mutation_event_ids
        or unmatched_mutation_event_ids
        or missing_mutation_candidate_ids
        or len(target_mutation_events)
        != len(target_mutation_event_ids)
    ):
        reason_code = "target_mutation_account_incomplete"
        required_proofs = (
            "unique_applied_mutation_event_per_target_candidate",
        )
    elif (
        required_renumber_effect_count
        != len(proof_facts.required_renumber_effect_keys)
        or matched_renumber_effect_count
        != required_renumber_effect_count
        or proof_facts.matched_renumber_effect_keys
        != proof_facts.required_renumber_effect_keys
    ):
        reason_code = "target_generated_effect_unmatched"
        required_proofs = (
            "complete_generated_renumber_effect_projection",
        )
    elif unexplained_target_operation_keys:
        reason_code = "target_effect_stream_unexplained"
        required_proofs = (
            "every_target_operation_explained",
        )
    elif not target_effects:
        reason_code = "target_act_effects_absent"
        required_proofs = ("complete_target_act_effect_stream",)
    elif deviating_effects:
        reason_code = "target_act_default_date_deviation"
        required_proofs = (
            "all_target_act_effects_restate_expected_default",
        )
    elif not exact_target_effects:
        reason_code = "target_effect_absent"
        required_proofs = ("unique_exact_target_effect",)
    elif len(exact_target_effects) > 1:
        reason_code = "target_effect_ambiguous"
        required_proofs = ("unique_exact_target_effect",)
    else:
        reason_code = "promotion_proofs_unproved"
        required_proofs = (
            "producer_owned_stage_to_final_payload_crosswalk",
            "independent_source_to_target_candidate_population_account",
            "complete_target_lifecycle_event_population_and_semantics",
            "trusted_target_scope_resolution_for_each_operation",
            "total_cross_act_candidate_set_conflict_precedence_account",
        )
    accepted = reason_code == "accepted"
    authorization = ExecutionAuthorization(
        executable=accepted,
        effect_execution_authorization=accepted,
        authorization_status=(
            "authorized" if accepted else "rejected"
        ),
        authorization_rule_id=FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID,
        owner_phase="finland.replay_product_assembly.cross_act_commencement",
        strict_disposition="record" if accepted else "block",
        quirks_disposition=(
            QuirksDisposition.APPLY
            if accepted
            else QuirksDisposition.BLOCK
        ),
        validator_status=reason_code,
        required_proofs=required_proofs,
        safe_default="preserve_original_effect_commencement",
        forbidden_shortcuts=(
            "treat_candidate_as_execution_authority",
            "treat_emitted_legal_operations_as_complete_inventory",
            "validate_only_selected_effect_default",
            "derive_temporal_semantics_from_source_instrument_effective",
            "authorize_candidates_independently_without_conflict_account",
            "select_effect_by_iteration_order",
        ),
        detail={
            "candidate": candidate.to_meta_row(),
            "proof_facts": proof_facts.to_meta_row(),
        },
    )
    return CrossActCommencementDisposition(
        candidate=candidate,
        reason_code=reason_code,
        proof_facts=proof_facts,
        authorization=authorization,
    )


def _cross_act_candidate_from_override(
    row: EffectLifecycleOverride,
) -> CrossActCommencementCandidate | None:
    if row.cross_act_disposition is not None:
        return row.cross_act_disposition.candidate
    return row.cross_act_candidate


def _validate_cross_act_disposition_receipts(
    lifecycle_overrides: Sequence[EffectLifecycleOverride],
    *,
    target_statute: str,
    canonical_ops: Sequence[LegalOperation],
    canonical_op_stages: Sequence[StageResult[list[ResolvedOp]]],
    mutation_events: Sequence[MutationEvent],
    temporal_events: Sequence[TemporalEvent],
) -> tuple[EffectLifecycleOverride, ...]:
    """Refuse a stale or hand-forged final disposition at projection."""

    rows = _typed_override_rows(lifecycle_overrides)
    for row in rows:
        disposition = row.cross_act_disposition
        if disposition is None:
            continue
        recomputed = authorize_cross_act_commencement_candidate(
            disposition.candidate,
            target_statute=target_statute,
            canonical_ops=canonical_ops,
            canonical_op_stages=canonical_op_stages,
            mutation_events=mutation_events,
            temporal_events=temporal_events,
        )
        if disposition != recomputed:
            raise ValueError(
                "cross-act commencement disposition disagrees with final "
                "canonical-operation validation"
            )
    return rows


def _matched_target_effects(
    *,
    row: EffectLifecycleOverride,
    source_effects: Sequence[EffectRef],
    canonical_ops: Sequence[LegalOperation] = (),
) -> tuple[EffectRef, ...]:
    if row.cross_act_candidate is not None:
        return ()
    disposition = row.cross_act_disposition
    if disposition is not None and not disposition.accepted:
        return ()
    authorized_effect_ids = (
        frozenset(disposition.proof_facts.exact_target_effect_ids)
        if disposition is not None
        else frozenset()
    )
    matches: list[EffectRef] = []
    seen: set[str] = set()
    for effect in source_effects:
        if effect.effect_id in seen:
            continue
        if row.effective and _is_repeal_operation_effect(effect):
            continue
        if authorized_effect_ids and effect.effect_id not in authorized_effect_ids:
            continue
        if not _effect_matches_override_scope(effect, row):
            continue
        if row.expected_effective:
            if disposition is not None:
                if (
                    effect.source_instrument.effective
                    != row.expected_effective
                ):
                    continue
                seen.add(effect.effect_id)
                matches.append(effect)
                continue
            source_provision = effect.source_provision
            if source_provision is None or not source_provision.span_id:
                continue
            operation_matches = tuple(
                op
                for op in canonical_ops
                if (
                    op.op_id == source_provision.span_id
                    and op.source is not None
                    and op.source.statute_id
                    == effect.source_instrument.instrument_id
                )
            )
            if (
                len(operation_matches) != 1
                or operation_matches[0].source is None
                or operation_matches[0].source.effective
                != row.expected_effective
            ):
                continue
        seen.add(effect.effect_id)
        matches.append(effect)
    return tuple(matches)


def _relations_from_lifecycle_overrides(
    lifecycle_overrides: Sequence[EffectLifecycleOverride],
    *,
    target_statute: str,
    source_effects: Sequence[EffectRef] = (),
    canonical_ops: Sequence[LegalOperation] = (),
) -> tuple[EffectRelation, ...]:
    relations: list[EffectRelation] = []
    for row in _typed_override_rows(lifecycle_overrides):
        cross_act_candidate = _cross_act_candidate_from_override(row)
        witness = (
            _source_witness(
                source_statute=row.source_statute,
                path=(cross_act_candidate.change.source_locator,),
                rule_id=cross_act_candidate.rule_id,
                text_excerpt=(
                    cross_act_candidate.change.schedule_clause_text
                ),
            )
            if cross_act_candidate is not None
            else _source_witness(
                source_statute=row.source_statute,
                path=("voimaantulo",),
                rule_id="fi.commencement_lifecycle_override",
            )
        )
        if witness is None:
            continue
        if row.effective:
            kind: EffectRelationKind = "changes_effect_commencement"
        elif row.context == "repeal_clause":
            kind = "repeals_effect"
        else:
            kind = "extends_effect_expiry"
        target_effects = _matched_target_effects(
            row=row,
            source_effects=source_effects,
            canonical_ops=canonical_ops,
        )
        if len(target_effects) != 1:
            target_instrument = _source_instrument(row.target_statute)
            if target_instrument is None:
                continue
            disposition = row.cross_act_disposition
            disposition_ambiguous_count = (
                len(disposition.proof_facts.exact_target_effect_ids)
                if (
                    disposition is not None
                    and disposition.reason_code
                    == "target_effect_ambiguous"
                )
                else 0
            )
            ambiguous_count = max(
                len(target_effects),
                disposition_ambiguous_count,
            )
            ambiguous = ambiguous_count > 1
            relations.append(
                EffectRelation(
                    relation_id=_relation_id(
                        row.source_statute,
                        kind,
                        row.target_statute,
                        row.scope.key,
                    ),
                    kind=kind,
                    source_provision=witness,
                    target_instrument=target_instrument,
                    target_resolution=(
                        EffectRelationTargetResolution(
                            kind="ambiguous_multiple_effects",
                            matched_effect_count=ambiguous_count,
                            non_executable_reason=(
                                "exact lifecycle override matched multiple "
                                "source-backed effects"
                            ),
                        )
                        if ambiguous
                        else None
                    ),
                    detail={
                        **row.to_meta_row(),
                        "unresolved_reason": (
                            (
                                "cross-act commencement candidate has not "
                                "received final execution authorization"
                            )
                            if row.cross_act_candidate is not None
                            else (
                                "cross-act commencement candidate was rejected "
                                f"by {disposition.reason_code}"
                            )
                            if disposition is not None
                            else "multiple matching source effects in current "
                            "projection context"
                            if ambiguous
                            else "no matching source effect in current "
                            "projection context"
                        ),
                    },
                )
            )
            continue
        target_effect = target_effects[0]
        relations.append(
            EffectRelation(
                relation_id=_relation_id(
                    row.source_statute,
                    kind,
                    target_effect.effect_id,
                ),
                kind=kind,
                source_provision=witness,
                target_effect=target_effect,
                detail=row.to_meta_row(),
            )
        )
    return tuple(relations)


def _relation_signals_after_exact_override_consumption(
    relation_signals: Sequence[EffectRelationSignal],
    lifecycle_overrides: Sequence[EffectLifecycleOverride],
    *,
    target_statute: str,
    source_effects: Sequence[EffectRef],
    canonical_ops: Sequence[LegalOperation] = (),
) -> tuple[EffectRelationSignal, ...]:
    """Retire a generic pending relation once an exact effect owns the claim."""

    consumed_claims = {
        (row.source_statute, row.target_statute, target_statute)
        for row in _typed_override_rows(lifecycle_overrides)
        if (
            row.cross_act_disposition is not None
            and row.cross_act_disposition.accepted
            and row.effective
            and row.scope.exact_target_address is not None
            and len(
                _matched_target_effects(
                    row=row,
                    source_effects=source_effects,
                    canonical_ops=canonical_ops,
                )
            )
            == 1
        )
    }
    return tuple(
        signal
        for signal in _typed_relation_signals(relation_signals)
        if not (
            signal.signal_kind == "pending_amendment"
            and signal.relation_kind == "modifies_effect"
            and signal.target_resolution == "target_instrument_resolved"
            and signal.source_finding
            == "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET"
            and not signal.route_reason
            and (
                signal.source_statute,
                signal.target_statute,
                signal.base_parent_id,
            )
            in consumed_claims
        )
    )


def _intended_lifecycle_kind_for_relation(relation: EffectRelation) -> EffectLifecycleEventKind | None:
    if relation.kind == "changes_effect_commencement":
        return "change_effect_commencement"
    if relation.kind == "repeals_effect":
        return "repeal_effect"
    if relation.kind == "extends_effect_expiry":
        return "change_effect_expiry"
    return None


def _lifecycle_event_from_unmatched_override_relation(
    *,
    row: EffectLifecycleOverride,
    relation: EffectRelation,
) -> EffectLifecycleEvent | None:
    lifecycle_kind = _intended_lifecycle_kind_for_relation(relation)
    if lifecycle_kind is None:
        return None
    return EffectLifecycleEvent(
        lifecycle_event_id=_lifecycle_id(relation.relation_id, "unresolved"),
        kind="unresolved_effect_target",
        source_provision=relation.source_provision,
        relation=relation,
        executable=False,
        intended_lifecycle_kind=lifecycle_kind,
        detail={
            "projection": "source_lifecycle_override",
            "executable_projection": False,
            "non_executable_reason": "override row did not match a source-backed target effect",
            **row.to_meta_row(),
        },
    )


def _lifecycle_event_from_override_relation(
    *,
    row: EffectLifecycleOverride,
    relation: EffectRelation,
) -> EffectLifecycleEvent | None:
    if relation.target_effect is None:
        return None
    if relation.kind == "changes_effect_commencement":
        lifecycle_kind: EffectLifecycleEventKind = "change_effect_commencement"
        effective = row.effective
        expires = ""
        expiry_convention = "exclusive_cutoff"
    elif relation.kind == "repeals_effect":
        lifecycle_kind = "repeal_effect"
        effective = row.effective or row.expiry
        expires = row.expiry or row.effective
        expiry_convention = "exclusive_cutoff"
    elif relation.kind == "extends_effect_expiry":
        lifecycle_kind = "change_effect_expiry"
        effective = ""
        expires = row.expiry
        expiry_convention = "inclusive_valid_until"
    else:
        return None
    return EffectLifecycleEvent(
        lifecycle_event_id=_lifecycle_id(relation.relation_id, lifecycle_kind),
        kind=lifecycle_kind,
        source_provision=relation.source_provision,
        effect=relation.target_effect,
        relation=relation,
        effective=effective,
        expires=expires,
        expiry_convention=expiry_convention,
        executable=True,
        detail={
            "projection": "source_lifecycle_override",
            "executable_projection": True,
            **row.to_meta_row(),
        },
    )


def _lifecycle_events_from_lifecycle_overrides(
    lifecycle_overrides: Sequence[EffectLifecycleOverride],
    *,
    target_statute: str,
    source_effects: Sequence[EffectRef] = (),
    canonical_ops: Sequence[LegalOperation] = (),
) -> tuple[EffectLifecycleEvent, ...]:
    events: list[EffectLifecycleEvent] = []
    for row in _typed_override_rows(lifecycle_overrides):
        relations = _relations_from_lifecycle_overrides(
            (row,),
            target_statute=target_statute,
            source_effects=source_effects,
            canonical_ops=canonical_ops,
        )
        for relation in relations:
            if relation.target_effect is None:
                event = _lifecycle_event_from_unmatched_override_relation(
                    row=row,
                    relation=relation,
                )
            else:
                event = _lifecycle_event_from_override_relation(row=row, relation=relation)
            if event is None:
                continue
            append_unique_effect_lifecycle_event(
                events,
                event,
                subject="Finland lifecycle override projection",
            )
    return tuple(events)


def _effects_matching_relation_signal(
    signal: EffectRelationSignal,
    source_effects: Sequence[EffectRef],
) -> tuple[EffectRef, ...]:
    if signal.target_resolution != "target_instrument_resolved" or not signal.target_statute:
        return ()
    matches: list[EffectRef] = []
    seen: set[str] = set()
    for effect in source_effects:
        if effect.effect_id in seen:
            continue
        if effect.source_instrument.instrument_id != signal.target_statute:
            continue
        seen.add(effect.effect_id)
        matches.append(effect)
    return tuple(matches)


def _relation_from_signal(
    signal: EffectRelationSignal,
    *,
    target_effect: EffectRef | None = None,
    target_resolution: EffectRelationTargetResolution | None = None,
    detail: dict[str, object] | None = None,
) -> EffectRelation | None:
    witness = _source_witness(
        source_statute=signal.source_statute,
        path=("routing",),
        rule_id=(
            "fi.pending_amendment_of_parent_effect_relation"
            if signal.signal_kind == "pending_amendment"
            else "fi.meta_repeal_effect_relation"
        ),
        text_excerpt=signal.message,
    )
    if witness is None:
        return None
    if target_effect is not None:
        return EffectRelation(
            relation_id=_relation_id(signal.source_statute, signal.signal_kind, target_effect.effect_id),
            kind=signal.relation_kind,
            source_provision=witness,
            target_effect=target_effect,
            target_resolution=target_resolution,
            detail={**signal.to_meta_row(), **(detail or {})},
        )
    target_instrument = (
        SourceInstrumentRef(instrument_id=signal.target_statute, title=signal.target_title)
        if signal.target_statute
        else None
    )
    if target_instrument is None:
        return None
    return EffectRelation(
        relation_id=_relation_id(signal.source_statute, signal.signal_kind, signal.target_statute),
        kind=signal.relation_kind,
        source_provision=witness,
        target_instrument=target_instrument,
        target_resolution=target_resolution,
        detail={**signal.to_meta_row(), **(detail or {})},
    )


def _relations_from_signals(
    relation_signals: Sequence[EffectRelationSignal],
    *,
    source_effects: Sequence[EffectRef] = (),
) -> tuple[EffectRelation, ...]:
    relations: list[EffectRelation] = []
    for signal in _typed_relation_signals(relation_signals):
        matched_effects = _effects_matching_relation_signal(signal, source_effects)
        if len(matched_effects) > 1:
            relation = _relation_from_signal(
                signal,
                target_resolution=EffectRelationTargetResolution(
                    kind="ambiguous_multiple_effects",
                    matched_effect_count=len(matched_effects),
                    non_executable_reason=(
                        "effect relation signal names an instrument but not "
                        "a unique source-backed effect"
                    ),
                ),
                detail={
                    "non_executable_reason": (
                        "effect relation signal names an instrument but not "
                        "a unique source-backed effect"
                    ),
                },
            )
            relation_candidates = (relation,) if relation is not None else ()
        else:
            relation_candidates = tuple(
                relation
                for effect in matched_effects
                if (relation := _relation_from_signal(signal, target_effect=effect)) is not None
            )
        if not relation_candidates:
            relation = _relation_from_signal(signal)
            relation_candidates = (relation,) if relation is not None else ()
        for relation in relation_candidates:
            append_unique_effect_relation(
                relations,
                relation,
                subject="Finland effect relation signal projection",
            )
    return tuple(relations)


def _unresolved_lifecycle_from_relation_signals(
    relation_signals: Sequence[EffectRelationSignal],
) -> tuple[EffectLifecycleEvent, ...]:
    events: list[EffectLifecycleEvent] = []
    for signal in _typed_relation_signals(relation_signals):
        if signal.target_statute:
            continue
        relation = _relation_from_signal(signal)
        witness = (
            relation.source_provision
            if relation is not None
            else _source_witness(
                source_statute=signal.source_statute,
                path=("routing",),
                rule_id=(
                    "fi.pending_amendment_of_parent_effect_unresolved"
                    if signal.signal_kind == "pending_amendment"
                    else "fi.meta_repeal_effect_unresolved"
                ),
                text_excerpt=signal.message,
            )
        )
        if witness is None:
            continue
        lifecycle_id = _lifecycle_id(signal.source_statute, signal.signal_kind, "unresolved")
        append_unique_effect_lifecycle_event(
            events,
            EffectLifecycleEvent(
                lifecycle_event_id=lifecycle_id,
                kind="unresolved_effect_target",
                source_provision=witness,
                relation=relation,
                executable=False,
                intended_relation_kind=signal.relation_kind,
                detail={
                    "projection": "effect_relation_signal",
                    **signal.to_meta_row(),
                },
            ),
            subject="Finland unresolved relation signal projection",
        )
    return tuple(events)


def _lifecycle_events_from_resolved_signal_relations(
    relations: Sequence[EffectRelation],
) -> tuple[EffectLifecycleEvent, ...]:
    events: list[EffectLifecycleEvent] = []
    for relation in relations:
        if relation.source_provision.rule_id != "fi.meta_repeal_effect_relation":
            continue
        if relation.kind != "repeals_effect" or relation.target_effect is None:
            continue
        lifecycle_id = _lifecycle_id(relation.relation_id, "repeal_effect")
        append_unique_effect_lifecycle_event(
            events,
            EffectLifecycleEvent(
                lifecycle_event_id=lifecycle_id,
                kind="repeal_effect",
                source_provision=relation.source_provision,
                effect=relation.target_effect,
                relation=relation,
                executable=False,
                detail={
                    "projection": "effect_relation_signal",
                    "executable_projection": False,
                    "non_executable_reason": "meta-repeal signal did not carry a deterministic repeal date",
                    **relation.detail,
                },
            ),
            subject="Finland resolved relation signal lifecycle projection",
        )
    return tuple(events)


def _lifecycle_events_from_unresolved_signal_relations(
    relations: Sequence[EffectRelation],
) -> tuple[EffectLifecycleEvent, ...]:
    events: list[EffectLifecycleEvent] = []
    signal_rule_ids = {
        "fi.pending_amendment_of_parent_effect_relation",
        "fi.meta_repeal_effect_relation",
    }
    for relation in relations:
        if relation.source_provision.rule_id not in signal_rule_ids:
            continue
        if relation.target_effect is not None:
            continue
        detail: dict[str, object] = dict(relation.detail)
        source_finding = str(detail.get("source_finding") or "").strip()
        if source_finding:
            detail["relation_source_finding"] = source_finding
            detail.pop("source_finding", None)
        if "non_executable_reason" not in detail:
            detail["non_executable_reason"] = (
                "effect relation signal did not bind a unique source-backed target effect"
            )
        lifecycle_id = _lifecycle_id(relation.relation_id, "unresolved")
        append_unique_effect_lifecycle_event(
            events,
            EffectLifecycleEvent(
                lifecycle_event_id=lifecycle_id,
                kind="unresolved_effect_target",
                source_provision=relation.source_provision,
                relation=relation,
                executable=False,
                intended_relation_kind=relation.kind,
                detail={
                    "projection": "effect_relation_signal",
                    "executable_projection": False,
                    **detail,
                },
            ),
            subject="Finland unresolved relation signal lifecycle projection",
        )
    return tuple(events)


def build_finland_effect_lifecycle(
    *,
    target_statute: str,
    canonical_ops: Sequence[LegalOperation],
    temporal_events: Sequence[TemporalEvent],
    lifecycle_overrides: Sequence[EffectLifecycleOverride] = (),
    relation_signals: Sequence[EffectRelationSignal] = (),
    known_source_effects: Sequence[EffectRef] = (),
    canonical_op_stages: Sequence[StageResult[list[ResolvedOp]]] = (),
    mutation_events: Sequence[MutationEvent] = (),
) -> FinlandEffectLifecycleProjection:
    """Build Finland's current effect-lifecycle evidence projection.

    Direct source-effect identity is minted from canonical operations and
    temporal carriers. Executable lifecycle projection currently comes from
    ``temporal_events``, which are already the replay-owned projection of those
    operations.
    """
    canonical_ops = _typed_legal_operations(canonical_ops)
    temporal_events = _typed_temporal_events(temporal_events)
    lifecycle_overrides = _validate_cross_act_disposition_receipts(
        lifecycle_overrides,
        target_statute=target_statute,
        canonical_ops=canonical_ops,
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
        temporal_events=temporal_events,
    )
    known_source_effects = _canonicalized_known_source_effects(
        _typed_source_effects(known_source_effects),
        canonical_ops,
        temporal_events=temporal_events,
        target_statute=target_statute,
    )
    source_effects = _merge_unique_source_effect_context(
        _source_effects_from_ops_and_temporal_events(
            target_statute=target_statute,
            canonical_ops=canonical_ops,
            temporal_events=temporal_events,
            known_source_effects=known_source_effects,
        ),
        _source_effects_from_composed_pending_signals(
            relation_signals,
            target_statute=target_statute,
        ),
    )
    source_effect_context = _merge_unique_source_effect_context(known_source_effects, source_effects)
    residual_relation_signals = (
        _relation_signals_after_exact_override_consumption(
            relation_signals,
            lifecycle_overrides,
            target_statute=target_statute,
            source_effects=source_effect_context,
            canonical_ops=canonical_ops,
        )
    )
    relations = merge_unique_effect_relations(
        _relations_from_lifecycle_overrides(
            lifecycle_overrides,
            target_statute=target_statute,
            source_effects=source_effect_context,
            canonical_ops=canonical_ops,
        ),
        _relations_from_signals(
            residual_relation_signals,
            source_effects=source_effect_context,
        ),
        subject="Finland effect lifecycle relations",
    )
    lifecycle_events = merge_unique_effect_lifecycle_events(
        _lifecycle_from_temporal_events(
            temporal_events,
            target_statute=target_statute,
            source_effects=source_effect_context,
        ),
        _lifecycle_events_from_lifecycle_overrides(
            lifecycle_overrides,
            target_statute=target_statute,
            source_effects=source_effect_context,
            canonical_ops=canonical_ops,
        ),
        _lifecycle_events_from_resolved_signal_relations(relations),
        _lifecycle_events_from_unresolved_signal_relations(relations),
        _unresolved_lifecycle_from_relation_signals(
            residual_relation_signals
        ),
        subject="Finland effect lifecycle events",
    )
    return FinlandEffectLifecycleProjection(
        source_effects=source_effects,
        relations=relations,
        lifecycle_events=lifecycle_events,
    )
