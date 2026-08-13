from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import lxml.etree as etree
import pytest
from typing import Any, cast

from lawvm.core.ir import IRNode, IRNodeKind, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    SourceInstrumentRef,
    SourceProvisionRef,
    lower_lifecycle_event_to_temporal_event,
)
from lawvm.core.compile_result import (
    SOURCE_PATHOLOGY_INTERNAL_DETAIL_RULE_ID,
    StrictProfile,
    strict_fail_reasons_from_finding_ledger,
)
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.temporal import (
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline_results import TimelineIssue
from lawvm.core.timeline import select_active_version
from lawvm.finland.effect_lifecycle_signals import (
    CrossActCommencementCandidate,
    EffectLifecycleOverride,
    EffectLifecycleOverrideScope,
    EffectRelationSignal,
)
from lawvm.finland import effect_lifecycle_projection as elp
from lawvm.finland.effect_lifecycle_projection import (
    FinlandEffectLifecycleProjection,
    _lifecycle_events_from_resolved_signal_relations,
    authorize_cross_act_commencement_candidate,
    build_finland_effect_lifecycle as _build_finland_effect_lifecycle,
)
from lawvm.finland.effective_date_authority import (
    FixedEntryIntoForceQualificationStatus,
    qualify_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.process_frontend_normalization import ProcessFrontendNormalizationContext
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.process_compile_signals import ProcessCompileSignalsContext
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.process_result_builder import ProcessCompatSinks, ProcessResultBuilder, ProcessSignalBuffers
from lawvm.finland.replay_capture import ReplayCaptureSinks
from lawvm.finland.replay_pipeline import ReplaySignalBuffers
from lawvm.finland.replay_product_assembly import (
    ReplayProductAssemblyRequest,
    _normalize_product_trees,
    _project_final_cross_act_commencement_changes,
)
from lawvm.finland.replay_products import ReplayProducts
from lawvm.finland.statute import ReplayState
from lawvm.finland.temporal_rewrites import (
    TemporalEventGroupMigration,
    _rebind_base_temporal_events_to_scoped_operations,
)
from tests.corpus_pin_helpers import pinned_replay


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
) -> tuple[
    tuple[EffectRef, ...],
    tuple[EffectRelation, ...],
    tuple[EffectLifecycleEvent, ...],
]:
    """Keep legacy test unpacking local to the test fixture.

    Production callers use ``FinlandEffectLifecycleProjection``'s named
    fields.  This adapter lets the older corpus tests retain their compact
    assertions without reintroducing a positional carrier in production.
    """
    projection = _build_finland_effect_lifecycle(
        target_statute=target_statute,
        canonical_ops=canonical_ops,
        temporal_events=temporal_events,
        lifecycle_overrides=lifecycle_overrides,
        relation_signals=relation_signals,
        known_source_effects=known_source_effects,
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )
    return projection.source_effects, projection.relations, projection.lifecycle_events


def _op() -> LegalOperation:
    return LegalOperation(
        op_id="op-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "4 a"),)),
        source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        group_id="g:2020/1:op-1",
    )


def _nonqualifying_temporal_authority() -> AmendmentTemporalAuthority:
    return AmendmentTemporalAuthority(
        effective_date=None,
        expiry_date=None,
        issue_date=None,
        effective_step="test_no_fixed_authority",
        primary_activation_rule=ActivationRule(kind="immediate"),
        typed_contingent=False,
    )


def _cross_act_candidate() -> CrossActCommencementCandidate:
    schedule = (
        "Tämä laki tulee voimaan 1 päivänä tammikuuta 2019. "
        "Lain 6 §:n 1 momentin 22 kohta tulee kuitenkin voimaan jo "
        "1 päivänä marraskuuta 2018."
    )
    source_bytes = (
        "<akomaNtoso><act><meta/><preface><p><docTitle>"
        "Laki Harmaan talouden selvitysyksiköstä annetun lain 6 §:n "
        "muuttamisesta annetun lain voimaantulosäännöksen muuttamisesta"
        "</docTitle></p></preface><preamble>"
        '<formula name="enactingClause"><blockContainer>'
        '<block name="substitutions"><i>muutetaan</i> Harmaan talouden '
        "selvitysyksiköstä annetun lain 6 §:n muuttamisesta annetun lain "
        "(<affectedDocument "
        'href="/akn/fi/act/statute/2018/414">414/2018'
        "</affectedDocument>) voimaantulosäännös seuraavasti:</block>"
        "</blockContainer></formula></preamble><body>"
        '<hcontainer name="statuteTextWrapper"><content>'
        f"<p>{schedule}</p>"
        "<p>Tämä laki tulee voimaan 22 päivänä lokakuuta 2018.</p>"
        "</content></hcontainer></body></act></akomaNtoso>"
    ).encode()
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )
    assert qualification.qualification_status is (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    )
    return CrossActCommencementCandidate(
        qualification=qualification
    )


def _cross_act_authority_evidence(
    operations: tuple[LegalOperation, ...],
) -> tuple[
    tuple[StageResult[list[ResolvedOp]], ...],
    tuple[MutationEvent, ...],
]:
    resolved_ops: list[ResolvedOp] = []
    mutation_events: list[MutationEvent] = []
    for index, operation in enumerate(operations):
        amendment_ops = AmendmentOp.from_lo(operation, index)
        assert len(amendment_ops) == 1
        amendment_op = amendment_ops[0]
        operation_source = operation.source
        assert operation_source is not None
        amendment_op.source_statute = operation_source.statute_id
        section_label = next(
            (
                label
                for kind, label in operation.target.path
                if kind == "section"
            ),
            operation.target.path[-1][1],
        )
        chapter_label = next(
            (
                label
                for kind, label in operation.target.path
                if kind == "chapter"
            ),
            None,
        )
        resolved_op = ResolvedOp.from_amendment_op(
            amendment_op,
            muutos_ir=operation.payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm=section_label,
            target_chapter=chapter_label,
            op_source=operation.source,
            target_address=operation.target,
            destination_address=operation.destination,
        )
        resolved_ops.append(resolved_op)
        resolved_address = resolved_op.resolved_target_address
        assert resolved_address is not None
        mutation_events.append(
            MutationEvent(
                op_id=resolved_op.op_id,
                source_statute=resolved_op.resolved_source_statute,
                action=resolved_op.resolved_action_type.value.casefold(),
                helper="test_cross_act_authority_evidence",
                outcome="applied",
                resolved_target_path=resolved_address.path,
                created_paths=(
                    (resolved_address.path,)
                    if resolved_op.resolved_action_type
                    is OpType.INSERT
                    else ()
                ),
                removed_paths=(
                    (resolved_address.path,)
                    if resolved_op.resolved_action_type
                    is OpType.REPEAL
                    else ()
                ),
                replaced_paths=(
                    (resolved_address.path,)
                    if resolved_op.resolved_action_type
                    is OpType.REPLACE
                    else ()
                ),
                renumbered_paths=(
                    (
                        (
                            resolved_address.path,
                            resolved_op.resolved_destination_address.path,
                        ),
                    )
                    if (
                        resolved_op.resolved_action_type
                        is OpType.RENUMBER
                        and resolved_op.resolved_destination_address
                        is not None
                    )
                    else ()
                ),
            )
        )
    stage: StageResult[list[ResolvedOp]] = StageResult(
        value=resolved_ops,
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=len(resolved_ops),
            owned=len(resolved_ops),
        ),
    )
    return (stage,), tuple(mutation_events)


def test_product_tree_normalization_preserves_materialization_issues() -> None:
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    issue = TimelineIssue(
        kind="temporal_operation_selector_unmatched",
        message="synthetic exact-selector miss",
        source_statute="2020/1",
    )
    products = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines=None,
        materialization_issues=(issue,),
    )

    normalized = _normalize_product_trees(products)

    assert normalized.materialization_issues == (issue,)


def test_known_source_effect_empty_excerpt_is_canonicalized_from_operation_source() -> None:
    source = OperationSource(
        statute_id="2020/1",
        title="Amending act",
        effective="2020-01-01",
        raw_text="lisätään lakiin uusi 4 a §",
    )
    op = LegalOperation(
        op_id="op-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "4 a"),)),
        source=source,
    )
    instrument = SourceInstrumentRef.from_operation_source(source)
    known_effect = EffectRef(
        effect_id="fi-effect:2020/1:op-1",
        source_instrument=instrument,
        target_statute="1990/1",
        target_address=op.target,
        source_provision=SourceProvisionRef(
            instrument=instrument,
            path=("op-1",),
            span_id="op-1",
            text_excerpt="",
            rule_id="fi.legal_operation.effect_declaration",
        ),
    )

    canonicalized = elp._canonicalized_known_source_effects((known_effect,), (op,))

    assert canonicalized[0].source_provision is not None
    assert canonicalized[0].source_provision.text_excerpt == source.raw_text
    source_effects, _relations, _lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(op,),
        temporal_events=(),
        known_source_effects=(known_effect,),
    )
    assert source_effects == ()


def test_effect_lifecycle_builder_returns_named_projection() -> None:
    projection = _build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
    )

    assert isinstance(projection, FinlandEffectLifecycleProjection)
    assert projection.source_effects == ()
    assert projection.relations == ()
    assert projection.lifecycle_events == ()


def test_finland_temporal_event_projects_to_effect_lifecycle_event() -> None:
    temporal = TemporalEvent(
        event_id="fi-temporary:2020/1:op-1:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(LegalAddress(path=(("section", "4 a"),)),),
        ),
        expires="2021-01-01",
        source=OperationSource(
            statute_id="2020/1",
            title="Temporary amendment",
            effective="2020-01-01",
            expires="2021-01-01",
            raw_text="väliaikaisesti",
        ),
        group_id="2020/1",
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(_op(),),
        temporal_events=(temporal,),
    )

    assert {effect.source_instrument.instrument_id for effect in source_effects} == {"2020/1"}
    assert relations == ()
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "expire_effect"
    assert lifecycle.effect is not None
    assert lifecycle.effect.source_instrument.instrument_id == "2020/1"
    assert lifecycle.effect.target_statute == "1990/1"
    assert lifecycle.temporal_event is temporal


def test_temporal_event_reuses_matching_operation_effect_identity() -> None:
    op = _op()
    temporal = TemporalEvent(
        event_id="fi-temporary:2020/1:op-1:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(op.target,),
        ),
        expires="2021-01-01",
        source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        group_id=op.group_id,
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(op,),
        temporal_events=(temporal,),
        relation_signals=(
            EffectRelationSignal.pending_amendment(
                source_statute="2021/2",
                target_statute="2020/1",
                target_title="Target amendment",
                base_parent_id="1990/1",
                source_finding="APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET",
                target_resolution="target_instrument_resolved",
            ),
        ),
    )

    assert len(source_effects) == 2
    operation_effect = next(
        effect
        for effect in source_effects
        if effect.source_instrument.instrument_id == "2020/1"
    )
    assert operation_effect.effect_id == "fi-effect:2020/1:op-1"
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].effect == operation_effect
    assert len(relations) == 1
    assert relations[0].target_effect == operation_effect
    assert "target_effect_resolution" not in relations[0].detail


def test_known_temporal_projection_uses_exact_event_to_operation_effect_crosswalk() -> None:
    scoped_group = "finland-johto:2020/1:subsection_commencement"
    op = replace(
        _op(),
        group_id=scoped_group,
    )
    assert op.source is not None
    temporal = TemporalEvent(
        event_id="fi-temporary:2020/1:op-1:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(op.target,),
        ),
        expires="2021-01-01",
        source=op.source,
        group_id=scoped_group,
        target_operation=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id=op.op_id,
        ),
    )
    instrument = SourceInstrumentRef.from_operation_source(op.source)
    known_temporal_effect = EffectRef(
        effect_id="fi-effect:2020/1:g:2020/1:op-1",
        source_instrument=instrument,
        target_statute="1990/1",
        target_address=op.target,
        projection_group_id="finland-johto:2020/1",
        source_provision=SourceProvisionRef(
            instrument=instrument,
            path=("finland-johto:2020/1",),
            span_id=temporal.event_id,
            rule_id="fi.temporal_event.lifecycle_projection",
        ),
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(op,),
        temporal_events=(temporal,),
        known_source_effects=(known_temporal_effect,),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2021/2",
                target_statute="2020/1",
                scope=EffectLifecycleOverrideScope.exact_addresses(
                    (op.target,)
                ),
                expiry="2022-12-31",
                context="accepted_amendment",
            ),
        ),
    )

    assert source_effects == ()
    change_expiry = next(
        event
        for event in lifecycle_events
        if event.kind == "change_effect_expiry"
    )
    assert change_expiry.executable is True
    assert change_expiry.effect is not None
    assert change_expiry.effect.effect_id == "fi-effect:2020/1:op-1"
    assert change_expiry.effect.source_provision is not None
    assert change_expiry.effect.source_provision.rule_id == (
        "fi.legal_operation.effect_declaration"
    )
    assert change_expiry.relation is not None
    assert change_expiry.relation.target_effect == change_expiry.effect
    assert next(
        relation
        for relation in relations
        if relation.kind == "extends_effect_expiry"
    ).target_effect == change_expiry.effect


def test_scoped_group_rewrite_emits_exact_temporal_event_migration() -> None:
    target = LegalAddress(path=(("section", "4"), ("subsection", "2")))
    source = OperationSource(
        statute_id="2020/1",
        effective="2020-01-01",
        expires="2022-01-01",
    )
    new_group = "finland-johto:2020/1:subsection_commencement"
    op = LegalOperation(
        op_id="op-scoped",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        source=source,
        group_id=new_group,
    )
    eligible = TemporalEvent(
        event_id="expiry-eligible",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(target,),
        ),
        expires="2022-01-01",
        source=source,
        group_id="finland-johto:2020/1",
    )
    untouched = (
        replace(eligible, event_id="wrong-source", source=replace(source, statute_id="2020/2")),
        replace(eligible, event_id="wrong-group", group_id="other-group"),
        replace(
            eligible,
            event_id="wrong-address",
            scope=TemporalScope(
                target_statute="1990/1",
                exact_addresses=(LegalAddress(path=(("section", "5"),)),),
            ),
        ),
        replace(eligible, event_id="wrong-kind", kind="revive"),
    )
    events = [eligible, *untouched]

    migrations = _rebind_base_temporal_events_to_scoped_operations(
        events,
        [op],
        source_statute="2020/1",
        new_group_id=new_group,
        exact_addresses=(target,),
    )

    assert migrations == (
        TemporalEventGroupMigration(
            event_id="expiry-eligible",
            source_statute="2020/1",
            target_address=target,
            old_group_id="finland-johto:2020/1",
            new_group_id=new_group,
            selector=TemporalOperationSelector(
                source_statute="2020/1",
                operation_id="op-scoped",
            ),
        ),
    )
    assert events[0] == replace(
        eligible,
        group_id=new_group,
        target_operation=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id="op-scoped",
        ),
        binding_mode=TemporalEventBindingMode.EXACT_OPERATION,
    )
    assert tuple(events[1:]) == untouched


def test_scoped_group_rewrite_banks_ambiguous_operation_unchanged() -> None:
    target = LegalAddress(path=(("section", "4"), ("subsection", "2")))
    source = OperationSource(statute_id="2020/1", expires="2022-01-01")
    new_group = "finland-johto:2020/1:subsection_commencement"
    event = TemporalEvent(
        event_id="expiry-ambiguous",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(target,),
        ),
        expires="2022-01-01",
        source=source,
        group_id="finland-johto:2020/1",
    )
    ops = [
        LegalOperation(
            op_id=f"op-{index}",
            sequence=index,
            action=StructuralAction.REPLACE,
            target=target,
            source=source,
            group_id=new_group,
        )
        for index in (1, 2)
    ]
    events = [event]

    migrations = _rebind_base_temporal_events_to_scoped_operations(
        events,
        ops,
        source_statute="2020/1",
        new_group_id=new_group,
        exact_addresses=(target,),
    )

    assert migrations == ()
    assert events == [event]


def test_temporal_projection_crosswalk_preserves_ambiguous_same_group_ops() -> None:
    first = _op()
    assert first.source is not None
    first_group = first.group_id
    assert first_group is not None
    second = replace(first, op_id="op-2", sequence=2)
    temporal = TemporalEvent(
        event_id="fi-temporary:2020/1:shared:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(first.target,),
        ),
        expires="2021-01-01",
        source=first.source,
        group_id=first_group,
    )
    instrument = SourceInstrumentRef.from_operation_source(first.source)
    known_temporal_effect = EffectRef(
        effect_id="fi-effect:2020/1:shared-temporal",
        source_instrument=instrument,
        target_statute="1990/1",
        target_address=first.target,
        projection_group_id=first_group,
        source_provision=SourceProvisionRef(
            instrument=instrument,
            path=(first_group,),
            span_id=temporal.event_id,
            rule_id="fi.temporal_event.lifecycle_projection",
        ),
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(first, second),
        temporal_events=(temporal,),
        known_source_effects=(known_temporal_effect,),
    )

    assert relations == ()
    assert {effect.effect_id for effect in source_effects} == {
        "fi-effect:2020/1:op-1",
        "fi-effect:2020/1:op-2",
    }
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].effect == known_temporal_effect


def test_finland_canonical_op_mints_source_effect_identity() -> None:
    op = _op()

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(op,),
        temporal_events=(),
    )

    assert relations == ()
    assert lifecycle_events == ()
    assert len(source_effects) == 1
    effect = source_effects[0]
    assert effect.effect_id == "fi-effect:2020/1:op-1"
    assert effect.projection_group_id == "g:2020/1:op-1"
    assert effect.target_statute == "1990/1"
    assert effect.target_address == op.target
    assert effect.source_provision is not None
    assert effect.source_provision.rule_id == "fi.legal_operation.effect_declaration"


def test_finland_repeal_op_mints_repeal_source_effect_identity() -> None:
    op = LegalOperation(
        op_id="repeal-section-15",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("chapter", "2"), ("section", "15"))),
        source=OperationSource(statute_id="2024/1100", effective="2025-01-01"),
        group_id="finland-johto:2024/1100",
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2023/681",
        canonical_ops=(op,),
        temporal_events=(),
    )

    assert relations == ()
    assert lifecycle_events == ()
    assert len(source_effects) == 1
    witness = source_effects[0].source_provision
    assert witness is not None
    assert witness.rule_id == "fi.legal_operation.repeal_effect_declaration"


def test_known_source_effect_context_rejects_conflicting_duplicate_ids() -> None:
    op = _op()
    conflicting_known_effect = EffectRef(
        effect_id="fi-effect:2020/1:op-1",
        source_instrument=SourceInstrumentRef(instrument_id="2020/1"),
        target_statute="not-the-parent",
        target_address=op.target,
    )

    with pytest.raises(ValueError, match="conflicting duplicate effect_id"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(op,),
            temporal_events=(),
            known_source_effects=(conflicting_known_effect,),
        )


def test_temporal_projection_reuses_known_source_effect_identity_without_reminting() -> None:
    target = LegalAddress(path=(("section", "4 a"),))
    instrument = SourceInstrumentRef(instrument_id="2020/1")
    witness = SourceProvisionRef(
        instrument=instrument,
        path=("phase", "effect"),
        rule_id="test.phase_source_effect",
    )
    known_effect = EffectRef(
        effect_id="phase-effect:2020/1:custom",
        source_instrument=instrument,
        target_statute="1990/1",
        target_address=target,
        projection_group_id="g:phase-custom",
        source_provision=witness,
    )
    temporal = TemporalEvent(
        event_id="fi-temporal:2020/1:custom:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(target,),
        ),
        expires="2022-01-01",
        source=OperationSource(statute_id="2020/1"),
        group_id="g:phase-custom",
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(temporal,),
        known_source_effects=(known_effect,),
    )

    assert source_effects == ()
    assert relations == ()
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].effect == known_effect
    assert lifecycle_events[0].temporal_event is temporal


def test_duplicate_operation_ids_use_full_effect_discriminator() -> None:
    source = OperationSource(statute_id="2020/1")
    first = LegalOperation(
        op_id="snapshot_section_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "1"), ("section", "1"))),
        source=source,
    )
    second = LegalOperation(
        op_id="snapshot_section_1",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "1"))),
        source=source,
    )

    source_effects, _relations, _lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(first, second),
        temporal_events=(),
    )

    assert tuple(effect.effect_id for effect in source_effects) == (
        "fi-effect:2020/1:snapshot_section_1:seq-1:target-chapter:1/section:1",
        "fi-effect:2020/1:snapshot_section_1:seq-2:target-chapter:2/section:1",
    )
    assert tuple(effect.target_address for effect in source_effects) == (first.target, second.target)


def test_colliding_operation_effect_ids_use_occurrence_discriminator() -> None:
    source = OperationSource(statute_id="1994/1486")
    target = LegalAddress(path=(("part", "1"), ("chapter", "6"), ("section", "70"), ("subsection", "1")))
    first = LegalOperation(
        op_id="snapshot_subsection_1_from_section_70",
        sequence=0,
        action=StructuralAction.INSERT,
        target=target,
        source=source,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Myynniksi ulkomaille katsotaan:"),
    )
    second = LegalOperation(
        op_id="snapshot_subsection_1_from_section_70",
        sequence=0,
        action=StructuralAction.INSERT,
        target=target,
        source=source,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Veroa ei suoriteta seuraavista myynneistä:"),
    )

    source_effects, _relations, _lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1993/1501",
        canonical_ops=(first, second),
        temporal_events=(),
    )

    assert tuple(effect.effect_id for effect in source_effects) == (
        "fi-effect:1994/1486:snapshot_subsection_1_from_section_70:"
        "seq-0:target-part:1/chapter:6/section:70/subsection:1:occ-1",
        "fi-effect:1994/1486:snapshot_subsection_1_from_section_70:"
        "seq-0:target-part:1/chapter:6/section:70/subsection:1:occ-2",
    )
    assert tuple(effect.target_address for effect in source_effects) == (target, target)


def test_duplicate_temporal_group_ids_use_event_and_target_discriminator() -> None:
    source = OperationSource(statute_id="2020/400")
    first = TemporalEvent(
        event_id="temporary:58a:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="2016/1227",
            exact_addresses=(LegalAddress(path=(("section", "58 a"),)),),
        ),
        source=source,
        group_id="finland-johto:2020/400",
    )
    second = TemporalEvent(
        event_id="temporary:58b:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="2016/1227",
            exact_addresses=(LegalAddress(path=(("section", "58 b"),)),),
        ),
        source=source,
        group_id="finland-johto:2020/400",
    )

    source_effects, _relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2016/1227",
        canonical_ops=(),
        temporal_events=(first, second),
    )

    assert tuple(effect.effect_id for effect in source_effects) == (
        "fi-effect:2020/400:finland-johto:2020/400:event-temporary:58a:expire:target-section:58_a",
        "fi-effect:2020/400:finland-johto:2020/400:event-temporary:58b:expire:target-section:58_b",
    )
    assert tuple(event.effect for event in lifecycle_events) == source_effects


def test_section_lifecycle_scope_is_not_an_exact_address() -> None:
    scope = EffectLifecycleOverrideScope.sections(("4 a §",))

    assert scope.kind == "section"
    assert scope.labels == ("4a",)
    assert scope.exact_target_address is None
    assert scope.to_meta()["scope_labels"] == ["4a"]


def test_mixed_lifecycle_scope_keeps_labels_and_addresses_distinct() -> None:
    address = LegalAddress(path=(("chapter", "2"), ("section", "8"),))

    scope = EffectLifecycleOverrideScope.mixed(labels=("4 a §",), addresses=(address,))

    assert scope.kind == "mixed"
    assert scope.exact_target_address is None
    assert scope.to_meta()["scope_labels"] == ["4a"]
    assert scope.to_meta()["scope_addresses"] == ["chapter:2/section:8"]


def test_lifecycle_scope_rejects_untyped_exact_addresses() -> None:
    with pytest.raises(TypeError, match="LegalAddress"):
        EffectLifecycleOverrideScope.exact_addresses(cast(Any, ("section:4a",)))


def test_lifecycle_scope_rejects_address_values_in_section_label_lane() -> None:
    address = LegalAddress(path=(("section", "4 a"),))

    with pytest.raises(TypeError, match="section labels"):
        EffectLifecycleOverrideScope.sections(cast(Any, (address,)))
    with pytest.raises(TypeError, match="section labels"):
        EffectLifecycleOverrideScope.mixed(
            labels=cast(Any, (address,)),
            addresses=(address,),
        )
    with pytest.raises(TypeError, match="section labels"):
        EffectLifecycleOverrideScope(kind="section", labels=cast(Any, (address,)))


def test_finland_pending_amendment_relation_signal_is_authority_input() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.pending_amendment(
                source_statute="2021/2",
                target_statute="2020/1",
                target_title="Target amendment",
                base_parent_id="1990/1",
                message="pending target unresolved",
                source_finding="APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED",
                target_resolution="target_instrument_unresolved",
            ),
        ),
    )

    assert source_effects == ()
    assert len(relations) == 1
    assert relations[0].kind == "modifies_effect"
    assert relations[0].target_instrument is not None
    assert relations[0].target_instrument.instrument_id == "2020/1"
    assert relations[0].detail["source_finding"] == "APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED"
    assert "resolved" not in relations[0].detail
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "unresolved_effect_target"
    assert lifecycle_events[0].detail["projection"] == "effect_relation_signal"


def test_relation_signal_duplicate_id_conflict_is_not_silently_skipped() -> None:
    with pytest.raises(ValueError, match="conflicting duplicate relation_id"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(),
            temporal_events=(),
            relation_signals=(
                EffectRelationSignal.pending_amendment(
                    source_statute="2021/2",
                    target_statute="2020/1",
                    target_title="First title",
                    target_resolution="target_instrument_resolved",
                ),
                EffectRelationSignal.pending_amendment(
                    source_statute="2021/2",
                    target_statute="2020/1",
                    target_title="Second title",
                    target_resolution="target_instrument_resolved",
                ),
            ),
        )


def test_unresolved_relation_signal_duplicate_event_conflict_is_not_silently_skipped() -> None:
    with pytest.raises(ValueError, match="conflicting duplicate lifecycle_event_id"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(),
            temporal_events=(),
            relation_signals=(
                EffectRelationSignal.pending_amendment(
                    source_statute="2021/2",
                    target_statute="",
                    message="first unresolved target",
                    source_finding="APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED",
                    target_resolution="target_instrument_unresolved",
                ),
                EffectRelationSignal.pending_amendment(
                    source_statute="2021/2",
                    target_statute="",
                    message="second unresolved target",
                    source_finding="APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED",
                    target_resolution="target_instrument_unresolved",
                ),
            ),
        )


def test_finland_pending_amendment_relation_signal_binds_known_effect() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(_op(),),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.pending_amendment(
                source_statute="2021/2",
                target_statute="2020/1",
                target_title="Target amendment",
                base_parent_id="1990/1",
                source_finding="APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET",
                target_resolution="target_instrument_resolved",
            ),
        ),
    )

    assert len(source_effects) == 2
    target_effect = next(
        effect
        for effect in source_effects
        if effect.source_instrument.instrument_id == "2020/1"
    )
    composed_effect = next(
        effect
        for effect in source_effects
        if effect.source_instrument.instrument_id == "2021/2"
    )
    assert composed_effect.source_provision is not None
    assert (
        composed_effect.source_provision.rule_id
        == "fi.pending_amendment_composed_effect_declaration"
    )
    assert len(relations) == 1
    assert relations[0].kind == "modifies_effect"
    assert relations[0].target_effect == target_effect
    assert relations[0].target_instrument is None
    assert "resolved" not in relations[0].detail
    assert "target_effect_id" not in relations[0].detail
    assert lifecycle_events == ()


def test_finland_pending_amendment_signal_does_not_bind_multiple_effects_by_instrument() -> None:
    op_a = _op()
    op_b = LegalOperation(
        op_id="op-2",
        sequence=2,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "5"),)),
        source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        group_id="g:2020/1:op-2",
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(op_a, op_b),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.pending_amendment(
                source_statute="2021/2",
                target_statute="2020/1",
                target_title="Target amendment",
                base_parent_id="1990/1",
                source_finding="APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET",
                target_resolution="target_instrument_resolved",
            ),
        ),
    )

    assert len(source_effects) == 3
    assert len(relations) == 1
    relation = relations[0]
    assert relation.kind == "modifies_effect"
    assert relation.target_effect is None
    assert relation.target_instrument is not None
    assert relation.target_instrument.instrument_id == "2020/1"
    assert relation.target_resolution is not None
    assert relation.target_resolution.kind == "ambiguous_multiple_effects"
    assert relation.target_resolution.matched_effect_count == 2
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.relation == relation
    assert lifecycle.executable is False
    lifecycle_relation = lifecycle.relation
    assert lifecycle_relation is not None
    assert lifecycle_relation.target_resolution is not None
    assert lifecycle_relation.target_resolution.kind == "ambiguous_multiple_effects"
    assert lifecycle.detail["relation_source_finding"] == (
        "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET"
    )
    assert "source_finding" not in lifecycle.detail
    assert strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"),
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=(),
        effect_lifecycle_events=lifecycle_events,
    ) == ["APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"]


def test_finland_meta_repeal_relation_signal_is_authority_input() -> None:
    _source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.meta_repeal(
                source_statute="2021/2",
                target_statute="2020/1",
                route_reason="citation_mismatch_skip",
                message="meta repeal recorded",
                source_finding="APPLY.META_REPEAL_EFFECT_RECORDED",
                target_resolution="target_instrument_resolved",
            ),
        ),
    )

    assert len(relations) == 1
    assert relations[0].kind == "repeals_effect"
    assert relations[0].target_instrument is not None
    assert relations[0].target_instrument.instrument_id == "2020/1"
    assert relations[0].detail["source_finding"] == "APPLY.META_REPEAL_EFFECT_RECORDED"
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.relation == relations[0]
    assert lifecycle.executable is False
    assert lifecycle.detail["relation_source_finding"] == "APPLY.META_REPEAL_EFFECT_RECORDED"
    assert "source_finding" not in lifecycle.detail
    assert strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"),
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=(),
        effect_lifecycle_events=lifecycle_events,
    ) == ["APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"]


def test_finland_meta_repeal_relation_signal_binds_known_effect() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(
            LegalOperation(
                op_id="op-old-amendment-4a",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "4 a"),)),
                source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                group_id="g:2020/1:old",
            ),
        ),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.meta_repeal(
                source_statute="2021/2",
                target_statute="2020/1",
                route_reason="citation_mismatch_skip",
                source_finding="APPLY.META_REPEAL_EFFECT_RECORDED",
                target_resolution="target_instrument_resolved",
            ),
        ),
    )

    assert len(source_effects) == 1
    assert len(relations) == 1
    assert relations[0].kind == "repeals_effect"
    assert relations[0].target_effect == source_effects[0]
    assert relations[0].target_instrument is None
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "repeal_effect"
    assert lifecycle.effect == source_effects[0]
    assert lifecycle.relation == relations[0]
    assert lifecycle.executable is False
    assert lifecycle.detail["projection"] == "effect_relation_signal"
    assert lifecycle.detail["non_executable_reason"] == (
        "meta-repeal signal did not carry a deterministic repeal date"
    )
    assert lower_lifecycle_event_to_temporal_event(lifecycle) is None


def test_finland_meta_repeal_signal_does_not_bind_multiple_effects_by_instrument() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(
            LegalOperation(
                op_id="op-old-amendment-4a",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "4 a"),)),
                source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                group_id="g:2020/1:old-4a",
            ),
            LegalOperation(
                op_id="op-old-amendment-5",
                sequence=2,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "5"),)),
                source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                group_id="g:2020/1:old-5",
            ),
        ),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.meta_repeal(
                source_statute="2021/2",
                target_statute="2020/1",
                route_reason="citation_mismatch_skip",
                source_finding="APPLY.META_REPEAL_EFFECT_RECORDED",
                target_resolution="target_instrument_resolved",
            ),
        ),
    )

    assert len(source_effects) == 2
    assert len(relations) == 1
    relation = relations[0]
    assert relation.kind == "repeals_effect"
    assert relation.target_effect is None
    assert relation.target_instrument is not None
    assert relation.target_instrument.instrument_id == "2020/1"
    assert relation.target_resolution is not None
    assert relation.target_resolution.kind == "ambiguous_multiple_effects"
    assert relation.target_resolution.matched_effect_count == 2
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.relation == relation
    assert lifecycle.executable is False
    lifecycle_relation = lifecycle.relation
    assert lifecycle_relation is not None
    assert lifecycle_relation.target_resolution is not None
    assert lifecycle_relation.target_resolution.kind == "ambiguous_multiple_effects"
    assert lifecycle.detail["relation_source_finding"] == "APPLY.META_REPEAL_EFFECT_RECORDED"
    assert "source_finding" not in lifecycle.detail
    assert strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"),
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=(),
        effect_lifecycle_events=lifecycle_events,
    ) == ["APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"]


def test_meta_repeal_lifecycle_uses_source_rule_id_not_detail_metadata() -> None:
    instrument = SourceInstrumentRef(instrument_id="2021/2")
    witness = SourceProvisionRef(
        instrument=instrument,
        path=("routing",),
        rule_id="fi.meta_repeal_effect_relation",
    )
    target_instrument = SourceInstrumentRef(instrument_id="2020/1")
    target_effect = EffectRef(
        effect_id="effect:2020/1:op-1",
        source_instrument=target_instrument,
        target_statute="1990/1",
        target_address=LegalAddress(path=(("section", "4 a"),)),
    )
    relation = EffectRelation(
        relation_id="relation:meta-repeal",
        kind="repeals_effect",
        source_provision=witness,
        target_effect=target_effect,
        detail={},
    )

    lifecycle_events = _lifecycle_events_from_resolved_signal_relations((relation,))

    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "repeal_effect"
    assert lifecycle_events[0].relation == relation


def test_finland_meta_repeal_unresolved_signal_emits_nonexecuting_lifecycle() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
        relation_signals=(
            EffectRelationSignal.meta_repeal(
                source_statute="2021/2",
                target_statute="",
                route_reason="citation_mismatch_skip",
                message="meta repeal unresolved",
                source_finding="APPLY.META_REPEAL_EFFECT_UNRESOLVED",
                target_resolution="target_instrument_unresolved",
            ),
        ),
    )

    assert source_effects == ()
    assert relations == ()
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "unresolved_effect_target"
    assert lifecycle_events[0].executable is False
    assert lifecycle_events[0].detail["source_finding"] == "APPLY.META_REPEAL_EFFECT_UNRESOLVED"


def test_finland_commencement_expiry_override_without_effect_stays_unresolved() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2021/2",
                target_statute="2020/1",
                scope=EffectLifecycleOverrideScope.sections(("4 a",)),
                expiry="2022-12-31",
                context="accepted_amendment",
            ),
        ),
    )

    assert source_effects == ()
    assert len(relations) == 1
    assert relations[0].kind == "extends_effect_expiry"
    assert relations[0].target_effect is None
    assert relations[0].target_instrument is not None
    assert relations[0].target_instrument.instrument_id == "2020/1"
    assert "resolved" not in relations[0].detail
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.effect is None
    assert lifecycle.relation == relations[0]
    assert lifecycle.intended_lifecycle_kind == "change_effect_expiry"
    assert "intended_lifecycle_kind" not in lifecycle.detail
    assert lifecycle.executable is False


def test_finland_commencement_expiry_override_matching_effect_is_executable() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(_op(),),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2021/2",
                target_statute="2020/1",
                scope=EffectLifecycleOverrideScope.sections(("4 a §",)),
                expiry="2022-12-31",
                context="accepted_amendment",
            ),
        ),
    )

    assert len(source_effects) == 1
    assert len(relations) == 1
    assert relations[0].kind == "extends_effect_expiry"
    assert relations[0].target_effect == source_effects[0]
    assert relations[0].target_instrument is None
    assert "resolved" not in relations[0].detail
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "change_effect_expiry"
    assert lifecycle.effect == source_effects[0]
    assert lifecycle.relation == relations[0]
    assert lifecycle.expires == "2022-12-31"
    assert lifecycle.expiry_convention == "inclusive_valid_until"
    assert lifecycle.executable is True
    temporal = lower_lifecycle_event_to_temporal_event(lifecycle)
    assert temporal is not None
    assert temporal.group_id == "g:2020/1:op-1"
    assert temporal.expires == "2023-01-01"
    assert temporal.scope.exact_addresses == (LegalAddress(path=(("section", "4 a"),)),)


def test_finland_commencement_effective_override_projects_executable_lifecycle() -> None:
    op = LegalOperation(
        op_id="op-chapter-1-section-4a",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "1"), ("section", "4 a"))),
        source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        group_id="g:2020/1:chapter-1-section-4a",
    )
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(op,),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2021/2",
                target_statute="2020/1",
                scope=EffectLifecycleOverrideScope.exact_addresses(
                    (LegalAddress(path=(("chapter", "1"), ("section", "4 a"))),)
                ),
                effective="2022-01-01",
                context="accepted_section_commencement",
            ),
        ),
    )

    assert len(relations) == 1
    assert relations[0].kind == "changes_effect_commencement"
    assert relations[0].target_effect == source_effects[0]
    assert source_effects[0].target_address == LegalAddress(
        path=(("chapter", "1"), ("section", "4 a"))
    )
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "change_effect_commencement"
    assert lifecycle_events[0].effective == "2022-01-01"
    assert lifecycle_events[0].executable is True
    temporal = lower_lifecycle_event_to_temporal_event(lifecycle_events[0])
    assert temporal is not None
    assert lifecycle_events[0].relation is not None
    assert temporal.group_id == lifecycle_events[0].relation.relation_id
    assert temporal.target_operation is not None
    assert temporal.target_operation.source_statute == "2020/1"
    assert temporal.target_operation.operation_id == "op-chapter-1-section-4a"


def test_cross_act_override_stays_unresolved_without_candidate_population_proof() -> None:
    item_22 = LegalOperation(
        op_id="exact_descendant_timeline_op_0",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "22"),
            )
        ),
        source=OperationSource(statute_id="2018/414", effective="2019-01-01"),
        group_id="finland-johto:2018/414",
    )
    item_23 = LegalOperation(
        op_id="exact_descendant_timeline_op_1",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "23"),
            )
        ),
        source=OperationSource(statute_id="2018/414", effective="2019-01-01"),
        group_id="finland-johto:2018/414",
    )

    candidate = _cross_act_candidate()
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((item_22, item_23))
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2011/1207",
        canonical_ops=(item_22, item_23),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )
    assert disposition.accepted is False
    assert (
        disposition.reason_code
        == "promotion_proofs_unproved"
    )
    assert (
        disposition.proof_facts.target_candidate_population_proved
        is False
    )
    assert (
        disposition.proof_facts.target_candidate_set_conflict_account_proved
        is False
    )
    assert disposition.proof_facts.target_scope_confidence_proved is False
    assert disposition.proof_facts.untrusted_scope_operation_keys
    assert disposition.proof_facts.target_lifecycle_stream_proved is False
    assert {
        "complete_target_lifecycle_event_population_and_semantics",
        "trusted_target_scope_resolution_for_each_operation",
        "total_cross_act_candidate_set_conflict_precedence_account",
    } <= set(disposition.authorization.required_proofs)
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2011/1207",
        canonical_ops=(item_22, item_23),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride.from_cross_act_disposition(
                disposition
            ),
        ),
        relation_signals=(
            EffectRelationSignal.pending_amendment(
                source_statute="2018/826",
                target_statute="2018/414",
                base_parent_id="2011/1207",
                source_finding=(
                    "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET"
                ),
                target_resolution="target_instrument_resolved",
            ),
        ),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )

    assert {
        effect.source_instrument.instrument_id for effect in source_effects
    } == {"2018/414", "2018/826"}
    assert len(relations) == 2
    relation = next(
        row
        for row in relations
        if row.kind == "changes_effect_commencement"
    )
    assert relation.kind == "changes_effect_commencement"
    assert relation.target_effect is None
    generic_relation = next(
        row for row in relations if row.kind == "modifies_effect"
    )
    assert generic_relation.target_effect is None
    assert generic_relation.detail["base_parent_id"] == "2011/1207"
    assert len(lifecycle_events) == 2
    lifecycle = next(
        event
        for event in lifecycle_events
        if "cross_act_disposition" in event.detail
    )
    assert lifecycle.relation == relation
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.executable is False
    assert all(
        event.kind == "unresolved_effect_target"
        and not event.executable
        for event in lifecycle_events
    )
    authorization = lifecycle.detail[
        "cross_act_disposition"
    ]["execution_authorization"]
    assert authorization["effect_execution_authorization"] is False
    operative_proof = lifecycle.detail["cross_act_disposition"][
        "candidate"
    ]["operative_proof"]
    assert operative_proof["operative_verb"] == "muuttaa"
    assert operative_proof["affected_document_href"] == (
        "/akn/fi/act/statute/2018/414"
    )
    assert operative_proof["source_anchor"]["byte_len"] == len(
        "muutetaan".encode()
    )
    assert operative_proof["affected_document_source_anchor"][
        "byte_len"
    ] == len("/akn/fi/act/statute/2018/414".encode())
    assert lifecycle.source_provision.text_excerpt == (
        candidate.change.schedule_clause_text
    )
    assert lifecycle.source_provision.path == (
        candidate.change.source_locator,
    )


def test_cross_act_rejected_disposition_cannot_carry_authorized_status() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((exact_op,))
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )
    authorization = disposition.authorization
    forged_authorizations = (
        replace(authorization, executable=True),
        replace(authorization, authorization_status="authorized"),
        replace(authorization, strict_disposition="record"),
        replace(
            authorization,
            quirks_disposition=QuirksDisposition.APPLY,
        ),
        replace(authorization, validator_status="accepted"),
    )

    for forged in forged_authorizations:
        with pytest.raises(
            ValueError,
            match="status disagrees with execution authorization",
        ):
            replace(disposition, authorization=forged)


def test_exact_commencement_override_with_multiple_effects_stays_unresolved() -> None:
    target = LegalAddress(
        path=(
            ("section", "6"),
            ("subsection", "1"),
            ("paragraph", "22"),
        )
    )
    operations = tuple(
        LegalOperation(
            op_id=f"duplicate-effect-{index}",
            sequence=index,
            action=StructuralAction.REPLACE,
            target=target,
            source=OperationSource(
                statute_id="2018/414",
                effective="2019-01-01",
            ),
        )
        for index in (1, 2)
    )

    candidate = _cross_act_candidate()
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence(operations)
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=operations,
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )
    assert (
        disposition.reason_code
        == "target_effect_ambiguous"
    )
    _effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2010/1207",
        canonical_ops=operations,
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride.from_cross_act_disposition(
                disposition
            ),
        ),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )

    assert len(relations) == 1
    assert relations[0].target_effect is None
    assert relations[0].target_resolution is not None
    assert (
        relations[0].target_resolution.kind
        == "ambiguous_multiple_effects"
    )
    assert relations[0].target_resolution.matched_effect_count == 2
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "unresolved_effect_target"
    assert lifecycle_events[0].executable is False
    assert lifecycle_events[0].effect is None
    assert strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"),
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=(),
        effect_lifecycle_events=lifecycle_events,
    ) == ["APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"]


def test_cross_act_commencement_default_date_mismatch_stays_unresolved() -> None:
    op = LegalOperation(
        op_id="effect-with-unexpected-date",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "22"),
            )
        ),
        source=OperationSource(
            statute_id="2018/414",
            effective="2018-12-01",
        ),
    )

    candidate = _cross_act_candidate()
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((op,))
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )
    assert (
        disposition.reason_code
        == "target_act_default_date_deviation"
    )
    _effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2010/1207",
        canonical_ops=(op,),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride.from_cross_act_disposition(
                disposition
            ),
        ),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )

    assert len(relations) == 1
    assert relations[0].target_effect is None
    assert relations[0].detail["expected_effective"] == "2019-01-01"
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "unresolved_effect_target"
    assert lifecycle_events[0].executable is False


def test_cross_act_candidate_alone_never_becomes_executable() -> None:
    candidate = _cross_act_candidate()
    op = LegalOperation(
        op_id="exact_descendant_timeline_op_0",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "22"),
            )
        ),
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )

    _effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2010/1207",
        canonical_ops=(op,),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride.from_cross_act_candidate(candidate),
        ),
    )

    assert len(relations) == 1
    assert relations[0].target_effect is None
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "unresolved_effect_target"
    assert lifecycle_events[0].executable is False
    candidate_meta = lifecycle_events[0].detail[
        "cross_act_candidate"
    ]
    assert candidate_meta["source_locator"] == (
        candidate.change.source_locator
    )
    assert candidate_meta["source_anchor"]["quote_hash"] == (
        candidate.change.source_anchor.quote_hash
    )


def test_cross_act_default_proof_covers_non_target_sibling_effects() -> None:
    candidate = _cross_act_candidate()
    operations = (
        LegalOperation(
            op_id="item-22",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(
                    ("section", "6"),
                    ("subsection", "1"),
                    ("paragraph", "22"),
                )
            ),
            source=OperationSource(
                statute_id="2018/414",
                effective="2019-01-01",
            ),
        ),
        LegalOperation(
            op_id="item-23",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(
                    ("section", "6"),
                    ("subsection", "1"),
                    ("paragraph", "23"),
                )
            ),
            source=OperationSource(
                statute_id="2018/414",
                effective="2019-02-01",
            ),
        ),
    )

    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence(operations)
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=operations,
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )

    assert (
        disposition.reason_code
        == "target_act_default_date_deviation"
    )
    assert disposition.authorization.effect_execution_authorization is False
    assert disposition.proof_facts.deviating_effect_ids == (
        "fi-effect:2018/414:item-23",
    )


def test_cross_act_default_proof_includes_wrong_date_repeal_effect() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    wrong_date_repeal = LegalOperation(
        op_id="repeal-item-24",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "24"),
            )
        ),
        source=OperationSource(
            statute_id="2018/414",
            effective="2099-01-01",
        ),
    )
    operations = (exact_op, wrong_date_repeal)
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence(operations)
    )

    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=operations,
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )

    assert disposition.reason_code == "target_act_default_date_deviation"
    assert disposition.proof_facts.target_effect_ids == (
        "fi-effect:2018/414:item-22",
        "fi-effect:2018/414:repeal-item-24",
    )
    assert disposition.proof_facts.deviating_effect_ids == (
        "fi-effect:2018/414:repeal-item-24",
    )
    assert disposition.authorization.effect_execution_authorization is False


def test_cross_act_authorizer_banks_temporal_inventory_but_cannot_prove_lifecycle() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((exact_op,))
    )
    lifecycle_rewrite = TemporalEvent(
        event_id="target-effect-delayed",
        kind="commence",
        scope=TemporalScope(
            target_statute="2018/414",
            exact_addresses=(candidate.change.target_address,),
        ),
        effective="2099-01-01",
        source=OperationSource(
            statute_id="2018/826",
            effective="2018-10-22",
        ),
    )

    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
        temporal_events=(lifecycle_rewrite,),
    )

    assert disposition.reason_code == "promotion_proofs_unproved"
    assert disposition.proof_facts.target_lifecycle_stream_proved is False
    assert disposition.proof_facts.target_temporal_event_count == 1
    assert disposition.proof_facts.target_temporal_event_ids == (
        "target-effect-delayed",
    )
    assert disposition.proof_facts.target_temporal_event_kinds == (
        "commence",
    )
    assert disposition.authorization.effect_execution_authorization is False


def test_cross_act_authorizer_rejects_blocking_target_stage_finding() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    clean_stages, mutation_events = _cross_act_authority_evidence(
        (exact_op,)
    )
    blocking_finding = Finding(
        kind="APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED",
        role="obligation",
        stage="test.cross_act_target_stage",
        detail={"witness": "synthetic blocking target-stage finding"},
        source_statute="2018/414",
        blocking=True,
    )
    blocked_stage = replace(
        clean_stages[0],
        findings=(blocking_finding,),
    )

    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=(blocked_stage,),
        mutation_events=mutation_events,
    )

    assert disposition.reason_code == "target_stage_blocking_finding"
    assert disposition.proof_facts.target_stage_blocking_finding_count == 1
    assert disposition.proof_facts.target_stage_blocking_finding_keys == (
        "2018/414:APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED:"
        "obligation:test.cross_act_target_stage",
    )
    assert disposition.authorization.effect_execution_authorization is False


def test_cross_act_authorizer_rejects_out_of_target_mutation_path() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((exact_op,))
    )
    sibling_path = (
        ("section", "6"),
        ("subsection", "1"),
        ("paragraph", "23"),
    )
    out_of_target_event = replace(
        mutation_events[0],
        replaced_paths=(
            candidate.change.target_address.path,
            sibling_path,
        ),
    )

    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=(out_of_target_event,),
    )

    assert disposition.reason_code == "target_mutation_account_incomplete"
    assert disposition.proof_facts.unmatched_mutation_event_ids
    assert disposition.proof_facts.missing_mutation_candidate_ids
    assert disposition.authorization.effect_execution_authorization is False


def test_stale_cross_act_disposition_is_rejected_against_final_operations() -> None:
    candidate = _cross_act_candidate()
    accepted_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "22"),
            )
        ),
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((accepted_op,))
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(accepted_op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
    )
    assert (
        disposition.reason_code
        == "promotion_proofs_unproved"
    )
    accepted_source = accepted_op.source
    assert accepted_source is not None
    changed_final_op = replace(
        accepted_op,
        source=replace(
            accepted_source,
            effective="2019-02-01",
        ),
    )

    with pytest.raises(
        ValueError,
        match="disagrees with final canonical-operation validation",
    ):
        build_finland_effect_lifecycle(
            target_statute="2010/1207",
            canonical_ops=(changed_final_op,),
            temporal_events=(),
            lifecycle_overrides=(
                EffectLifecycleOverride.from_cross_act_disposition(
                    disposition
                ),
            ),
            canonical_op_stages=canonical_op_stages,
            mutation_events=mutation_events,
        )


def test_stale_cross_act_disposition_is_rejected_against_temporal_stream() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((exact_op,))
    )
    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events,
        temporal_events=(),
    )
    target_event = TemporalEvent(
        event_id="later-target-lifecycle-event",
        kind="suspend",
        scope=TemporalScope(target_statute="2018/414"),
        effective="2020-01-01",
        source=OperationSource(
            statute_id="2019/999",
            effective="2020-01-01",
        ),
    )

    with pytest.raises(
        ValueError,
        match="disagrees with final canonical-operation validation",
    ):
        build_finland_effect_lifecycle(
            target_statute="2010/1207",
            canonical_ops=(exact_op,),
            temporal_events=(target_event,),
            lifecycle_overrides=(
                EffectLifecycleOverride.from_cross_act_disposition(
                    disposition
                ),
            ),
            canonical_op_stages=canonical_op_stages,
            mutation_events=mutation_events,
        )


def test_cross_act_stage_match_requires_intrinsic_operation_and_payload_identity() -> None:
    candidate = _cross_act_candidate()
    staged_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="6",
            text="staged payload",
        ),
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((staged_op,))
    )
    final_variants = (
        replace(staged_op, op_id="different-intrinsic-op"),
        replace(
            staged_op,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="6",
                text="different final payload",
            ),
        ),
    )

    for final_op in final_variants:
        disposition = authorize_cross_act_commencement_candidate(
            candidate,
            target_statute="2010/1207",
            canonical_ops=(final_op,),
            canonical_op_stages=canonical_op_stages,
            mutation_events=mutation_events,
        )

        assert (
            disposition.reason_code
            == "target_stage_candidate_unmatched"
        )
        assert disposition.proof_facts.matched_stage_candidate_ids == ()
        assert (
            disposition.authorization.effect_execution_authorization
            is False
        )


def test_cross_act_authorizer_rejects_residual_only_target_stage() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    clean_stages, mutation_events = _cross_act_authority_evidence(
        (exact_op,)
    )
    residual_stage: StageResult[list[ResolvedOp]] = StageResult(
        value=[],
        residuals=(
            Residual(
                kind="unowned_violation",
                reason="synthetic rejected target candidate",
                scope="candidate_ops",
                source_unit_id="2018/414",
            ),
        ),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=1,
            violation=1,
        ),
    )

    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=(*clean_stages, residual_stage),
        mutation_events=mutation_events,
    )

    assert disposition.reason_code == "target_stage_ambiguous"
    assert disposition.proof_facts.target_stage_count == 2
    assert disposition.authorization.effect_execution_authorization is False


def test_cross_act_authorizer_accounts_for_emitted_repeal_candidate() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    repeal_op = LegalOperation(
        op_id="repeal-item-24",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(
                ("section", "6"),
                ("subsection", "1"),
                ("paragraph", "24"),
            )
        ),
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((exact_op, repeal_op))
    )

    disposition = authorize_cross_act_commencement_candidate(
        candidate,
        target_statute="2010/1207",
        canonical_ops=(exact_op,),
        canonical_op_stages=canonical_op_stages,
        mutation_events=mutation_events[:1],
    )

    assert (
        disposition.reason_code
        == "target_stage_candidate_unmatched"
    )
    assert disposition.proof_facts.target_stage_candidate_count == 2
    assert len(disposition.proof_facts.matched_stage_candidate_ids) == 1
    assert disposition.authorization.effect_execution_authorization is False


def test_failed_mutation_blocks_cross_act_at_production_assembly_seam() -> None:
    candidate = _cross_act_candidate()
    exact_op = LegalOperation(
        op_id="item-22",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=candidate.change.target_address,
        source=OperationSource(
            statute_id="2018/414",
            effective="2019-01-01",
        ),
    )
    canonical_op_stages, mutation_events = (
        _cross_act_authority_evidence((exact_op,))
    )
    failed_events = (
        replace(
            mutation_events[0],
            outcome="failed",
            failure_reason="synthetic apply failure",
        ),
    )
    signals = ReplaySignalBuffers.empty()
    signals.commencement_expiry_overrides.append(
        EffectLifecycleOverride.from_cross_act_candidate(candidate)
    )
    signals.canonical_op_stages.extend(canonical_op_stages)
    signals.mutation_events.extend(failed_events)
    signals.temporal_events.append(
        TemporalEvent(
            event_id="production-target-lifecycle-event",
            kind="suspend",
            scope=TemporalScope(target_statute="2018/414"),
            effective="2020-01-01",
            source=OperationSource(
                statute_id="2019/999",
                effective="2020-01-01",
            ),
        )
    )
    request = ReplayProductAssemblyRequest(
        parent_id="2010/1207",
        mode="legal_pit",
        as_of=None,
        profile=cast(Any, None),
        plan=cast(Any, None),
        corpus=cast(Any, None),
        oracle_selector=cast(Any, None),
        replay_fold_state=cast(Any, None),
        capture_sinks=ReplayCaptureSinks(
            compiled_ops=None,
            legal_operations=[exact_op],
            failed_ops=None,
        ),
        signals=signals,
        build_full_products=False,
        strict_johto_temporal=False,
        replay_meta_out=None,
        replay_print=lambda _message: None,
        debug_enabled=False,
        debug_log=lambda _message, _value: None,
    )

    _project_final_cross_act_commencement_changes(request)

    dispositions = tuple(
        row.cross_act_disposition
        for row in signals.commencement_expiry_overrides
        if row.cross_act_disposition is not None
    )
    assert len(dispositions) == 1
    disposition = dispositions[0]
    assert (
        disposition.reason_code
        == "target_mutation_account_incomplete"
    )
    assert disposition.proof_facts.failed_mutation_event_ids
    assert disposition.proof_facts.target_temporal_event_ids == (
        "production-target-lifecycle-event",
    )
    assert disposition.proof_facts.target_temporal_event_kinds == (
        "suspend",
    )
    assert disposition.proof_facts.target_lifecycle_stream_proved is False
    finding = next(
        row
        for row in signals.findings
        if row.source_statute == "2018/826"
    )
    assert finding.kind == "APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"
    assert finding.blocking is True
    lifecycle = next(
        row
        for row in signals.effect_lifecycle_events
        if row.source_provision.instrument.instrument_id == "2018/826"
    )
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.executable is False
    assert lower_lifecycle_event_to_temporal_event(lifecycle) is None


def test_real_2018_826_preserves_prior_state_without_producer_crosswalk() -> None:
    result = pinned_replay(
        "2010/1207",
        mode="legal_pit",
        stop_before="2019/921",
        as_of="2018-11-15",
        quiet=True,
    )
    timelines = result.products.timelines
    assert timelines is not None
    item_22 = LegalAddress(
        path=(
            ("section", "6"),
            ("subsection", "1"),
            ("paragraph", "22"),
        )
    )
    item_23 = LegalAddress(
        path=(
            ("section", "6"),
            ("subsection", "1"),
            ("paragraph", "23"),
        )
    )

    before = select_active_version(timelines[item_22], "2018-10-31")
    item_22_active = select_active_version(
        timelines[item_22], "2018-11-15"
    )
    item_23_active = select_active_version(
        timelines[item_23], "2018-11-15"
    )
    assert before is not None and before.source is not None
    assert before.source.statute_id == "2017/923"
    assert item_22_active is not None and item_22_active.source is not None
    assert item_22_active.effective == "2018-07-01"
    assert item_22_active.source.statute_id == "2017/923"
    assert item_23_active is not None and item_23_active.source is not None
    assert item_23_active.source.statute_id == "2017/923"
    assert item_23_active.effective == "2018-07-01"

    relations = tuple(
        relation
        for relation in result.products.effect_relations
        if relation.source_provision.instrument.instrument_id == "2018/826"
    )
    assert len(relations) == 1
    assert relations[0].kind == "changes_effect_commencement"
    assert relations[0].target_effect is None
    lifecycle = next(
        event
        for event in result.products.effect_lifecycle_events
        if (
            event.source_provision.instrument.instrument_id
            == "2018/826"
        )
    )
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.executable is False
    assert lower_lifecycle_event_to_temporal_event(lifecycle) is None
    disposition = lifecycle.detail["cross_act_disposition"]
    assert disposition["disposition_reason"] == (
        "target_stage_candidate_unmatched"
    )
    assert disposition["execution_authorization"][
        "effect_execution_authorization"
    ] is False
    unresolved_finding = next(
        finding
        for finding in result.findings
        if (
            finding.kind
            == "APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"
            and finding.source_statute == "2018/826"
            and finding.detail.get("disposition_reason")
            == "target_stage_candidate_unmatched"
        )
    )
    assert unresolved_finding.blocking is True
    assert unresolved_finding.detail["candidate"]["operative_proof"][
        "affected_document_href"
    ] == "/akn/fi/act/statute/2018/414"


def test_real_2015_711_binds_typed_commencement_to_column_only_ops() -> None:
    result = pinned_replay(
        "2015/238",
        oracle_version="20150711",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )

    events = tuple(
        event
        for event in result.products.temporal_events
        if event.group_id == "finland-johto:2015/711"
    )
    assert len(events) == 1
    event = events[0]
    assert event.event_id == (
        "fi-temporal:finland-johto:2015/711:commence"
    )
    assert event.effective == "2015-06-16"
    assert event.binding_mode.value == "operation_group"
    assert event.source is not None
    assert event.source.statute_id == "2015/711"
    assert event.source.source_anchor is not None


def test_real_2018_826_unresolved_receipt_survives_light_products() -> None:
    result = pinned_replay(
        "2010/1207",
        mode="legal_pit",
        stop_before="2019/921",
        as_of="2018-11-15",
        quiet=True,
        build_full_products=False,
    )

    assert result.products.timelines is None
    lifecycle_events = tuple(
        event
        for event in result.products.effect_lifecycle_events
        if event.source_provision.instrument.instrument_id == "2018/826"
    )
    assert len(lifecycle_events) == 1
    lifecycle = lifecycle_events[0]
    assert lifecycle.kind == "unresolved_effect_target"
    assert lifecycle.executable is False
    assert lifecycle.detail["cross_act_disposition"][
        "execution_authorization"
    ]["authorization_status"] == "rejected"
    assert lifecycle.detail["cross_act_disposition"][
        "disposition_reason"
    ] == "target_stage_candidate_unmatched"


def test_finland_commencement_override_does_not_revive_repeal_effect() -> None:
    repeal_op = LegalOperation(
        op_id="snapshot_section_15",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("chapter", "2"), ("section", "15"))),
        source=OperationSource(statute_id="2024/1100", effective="2025-01-01"),
        group_id="finland-johto:2024/1100",
    )
    replace_op = LegalOperation(
        op_id="snapshot_section_16",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "16"))),
        source=OperationSource(statute_id="2024/1100", effective="2025-01-01"),
        group_id="finland-johto:2024/1100",
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2023/681",
        canonical_ops=(repeal_op, replace_op),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2024/1100",
                target_statute="2024/1100",
                scope=EffectLifecycleOverrideScope.instrument(),
                effective="2025-04-01",
                context="accepted_subsection_commencement",
            ),
            EffectLifecycleOverride(
                source_statute="2024/1100",
                target_statute="2024/1100",
                scope=EffectLifecycleOverrideScope.sections(("15",)),
                expiry="2025-01-01",
                context="repeal_clause",
            ),
        ),
    )

    repeal_effect = next(effect for effect in source_effects if effect.target_address == repeal_op.target)
    replace_effect = next(effect for effect in source_effects if effect.target_address == replace_op.target)
    commencement_relations = [
        relation for relation in relations if relation.kind == "changes_effect_commencement"
    ]
    repeal_relations = [relation for relation in relations if relation.kind == "repeals_effect"]
    assert [relation.target_effect for relation in commencement_relations] == [replace_effect]
    assert [relation.target_effect for relation in repeal_relations] == [repeal_effect]
    commencement_events = [
        event for event in lifecycle_events if event.kind == "change_effect_commencement"
    ]
    repeal_events = [event for event in lifecycle_events if event.kind == "repeal_effect"]
    assert [event.effect for event in commencement_events] == [replace_effect]
    assert [event.effect for event in repeal_events] == [repeal_effect]


def test_finland_known_generic_repeal_effect_is_canonicalized_before_commencement_matching() -> None:
    target = LegalAddress(path=(("chapter", "2"), ("section", "15")))
    source_instrument = SourceInstrumentRef(instrument_id="2024/1100")
    generic_known_effect = EffectRef(
        effect_id="fi-effect:2024/1100:snapshot_section_15",
        source_instrument=source_instrument,
        target_statute="2023/681",
        target_address=target,
        projection_group_id="finland-johto:2024/1100",
        source_provision=SourceProvisionRef(
            instrument=source_instrument,
            path=("snapshot_section_15",),
            span_id="snapshot_section_15",
            rule_id="fi.legal_operation.effect_declaration",
        ),
    )
    repeal_op = LegalOperation(
        op_id="snapshot_section_15",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=target,
        source=OperationSource(statute_id="2024/1100", effective="2025-01-01"),
        group_id="finland-johto:2024/1100",
    )

    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="2023/681",
        canonical_ops=(repeal_op,),
        temporal_events=(),
        known_source_effects=(generic_known_effect,),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2024/1100",
                target_statute="2024/1100",
                scope=EffectLifecycleOverrideScope.instrument(),
                effective="2025-04-01",
                context="accepted_subsection_commencement",
            ),
            EffectLifecycleOverride(
                source_statute="2024/1100",
                target_statute="2024/1100",
                scope=EffectLifecycleOverrideScope.sections(("15",)),
                expiry="2025-01-01",
                context="repeal_clause",
            ),
        ),
    )

    assert source_effects == ()
    commencement_relations = [
        relation for relation in relations if relation.kind == "changes_effect_commencement"
    ]
    repeal_relations = [relation for relation in relations if relation.kind == "repeals_effect"]
    assert len(commencement_relations) == 1
    assert commencement_relations[0].target_effect is None
    assert commencement_relations[0].target_instrument is not None
    assert len(repeal_relations) == 1
    assert repeal_relations[0].target_effect is not None
    assert repeal_relations[0].target_effect.source_provision is not None
    assert (
        repeal_relations[0].target_effect.source_provision.rule_id
        == "fi.legal_operation.repeal_effect_declaration"
    )
    assert "change_effect_commencement" not in {event.kind for event in lifecycle_events}
    assert [event.kind for event in lifecycle_events if event.executable] == ["repeal_effect"]


def test_finland_repeal_override_projects_executable_lifecycle_when_effect_matches() -> None:
    source_effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(
            LegalOperation(
                op_id="op-self-4a",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "4 a"),)),
                source=OperationSource(statute_id="2021/2", effective="2022-01-01"),
                group_id="g:2021/2:self-4a",
            ),
        ),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2021/2",
                target_statute="2021/2",
                scope=EffectLifecycleOverrideScope.sections(("4 a",)),
                expiry="2022-01-01",
                context="repeal_clause",
            ),
        ),
    )

    assert len(relations) == 1
    assert relations[0].kind == "repeals_effect"
    assert relations[0].target_effect == source_effects[0]
    assert len(lifecycle_events) == 1
    assert lifecycle_events[0].kind == "repeal_effect"
    assert lifecycle_events[0].expires == "2022-01-01"
    assert lifecycle_events[0].executable is True
    temporal = lower_lifecycle_event_to_temporal_event(lifecycle_events[0])
    assert temporal is not None
    assert lifecycle_events[0].relation is not None
    assert temporal.group_id == lifecycle_events[0].relation.relation_id


def test_finland_lifecycle_projection_rejects_serialized_override_meta() -> None:
    with pytest.raises(TypeError, match="EffectLifecycleOverride"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(),
            temporal_events=(),
            lifecycle_overrides=cast(Any, (
                {
                    "source_statute": "2021/2",
                    "target_statute": "2020/1",
                    "scope_kind": "section",
                    "scope_labels": ("4 a",),
                    "expiry": "2022-12-31",
                    "context": "accepted_amendment",
                },
            )),
        )


def test_finland_lifecycle_projection_rejects_untyped_primary_lanes() -> None:
    with pytest.raises(TypeError, match="LegalOperation"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=cast(Any, ({"op_id": "op-1"},)),
            temporal_events=(),
        )
    with pytest.raises(TypeError, match="TemporalEvent"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(),
            temporal_events=cast(Any, ({"event_id": "event-1"},)),
        )
    with pytest.raises(TypeError, match="EffectRef"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(),
            temporal_events=(),
            known_source_effects=cast(Any, ("effect:1",)),
        )


def test_finland_lifecycle_override_rejects_untyped_string_fields() -> None:
    scope = EffectLifecycleOverrideScope.sections(("4 a",))

    with pytest.raises(TypeError, match="source_statute"):
        EffectLifecycleOverride(
            source_statute=cast(Any, 2021),
            target_statute="2020/1",
            scope=scope,
            expiry="2022-12-31",
            context="accepted_amendment",
        )
    with pytest.raises(TypeError, match="expiry"):
        EffectLifecycleOverride(
            source_statute="2021/2",
            target_statute="2020/1",
            scope=scope,
            expiry=cast(Any, object()),
            context="accepted_amendment",
        )


def test_finland_relation_signal_rejects_untyped_string_fields() -> None:
    with pytest.raises(TypeError, match="target_title"):
        EffectRelationSignal.pending_amendment(
            source_statute="2021/2",
            target_statute="2020/1",
            target_title=cast(Any, object()),
            target_resolution="target_instrument_resolved",
        )
    with pytest.raises(TypeError, match="message"):
        EffectRelationSignal.meta_repeal(
            source_statute="2021/2",
            target_statute="2020/1",
            message=cast(Any, object()),
            target_resolution="target_instrument_resolved",
        )
    with pytest.raises(ValueError, match="target resolution"):
        EffectRelationSignal.pending_amendment(
            source_statute="2021/2",
            target_statute="2020/1",
            target_resolution=cast(Any, "resolved"),
        )
    with pytest.raises(ValueError, match="requires target_statute"):
        EffectRelationSignal.meta_repeal(
            source_statute="2021/2",
            target_statute="",
            target_resolution="target_instrument_resolved",
        )


def test_process_result_builder_preserves_effect_lifecycle_side_channels() -> None:
    instrument = SourceInstrumentRef(instrument_id="2024/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    effect = EffectRef(effect_id="effect:1", source_instrument=instrument, source_provision=witness)
    lifecycle = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:1",
        kind="unresolved_effect_target",
        source_provision=witness,
        executable=False,
    )
    buffers = ProcessSignalBuffers.empty()
    buffers.source_effects.append(effect)
    buffers.effect_lifecycle_events.append(lifecycle)
    builder = ProcessResultBuilder(
        amendment_id="2024/1",
        buffers=buffers,
        migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0,
        sinks=ProcessCompatSinks(
            failed_ops_out=None,
            source_pathologies_out=None,
            elaboration_observations_out=None,
            sparse_slot_bindings_out=None,
            sparse_leftovers_out=None,
            commencement_expiry_overrides_out=None,
            mutation_events_out=None,
            mutation_invariant_reports_out=None,
        ),
    )

    result = builder.build(output_state="state")

    assert result.source_effects == (effect,)
    assert result.effect_lifecycle_events == (lifecycle,)


def test_process_result_builder_projects_pending_relation_from_typed_signal() -> None:
    buffers = ProcessSignalBuffers.empty()
    buffers.effect_relation_signals.append(
        EffectRelationSignal.pending_amendment(
            source_statute="2022/708",
            target_statute="2020/1233",
            target_title="Laki valmiuslain 109 §:n muuttamisesta",
            base_parent_id="2011/1552",
            source_finding="APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET",
            target_resolution="target_instrument_resolved",
        )
    )
    builder = ProcessResultBuilder(
        amendment_id="2022/708",
        buffers=buffers,
        migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0,
        sinks=ProcessCompatSinks(
            failed_ops_out=None,
            source_pathologies_out=None,
            elaboration_observations_out=None,
            sparse_slot_bindings_out=None,
            sparse_leftovers_out=None,
            commencement_expiry_overrides_out=None,
            mutation_events_out=None,
            mutation_invariant_reports_out=None,
        ),
        target_statute="2011/1552",
    )

    result = builder.build(output_state="state")

    assert {
        effect.source_instrument.instrument_id
        for effect in result.source_effects
    } == {"2022/708"}
    assert len(result.effect_relations) == 1
    relation = result.effect_relations[0]
    assert relation.kind == "modifies_effect"
    assert relation.target_instrument is not None
    assert relation.target_instrument.instrument_id == "2020/1233"


def test_process_result_builder_rejects_conflicting_projected_relation_id() -> None:
    instrument = SourceInstrumentRef(instrument_id="2022/708")
    buffers = ProcessSignalBuffers.empty()
    buffers.effect_relations.append(
        EffectRelation(
            relation_id="fi-effect-relation:2022/708:pending_amendment:2020/1233",
            kind="modifies_effect",
            source_provision=SourceProvisionRef(
                instrument=instrument,
                path=("routing",),
                rule_id="fi.pending_amendment_of_parent_effect_relation",
            ),
            target_instrument=SourceInstrumentRef(instrument_id="2020/1233", title="Old title"),
            detail={"source_finding": "old"},
        )
    )
    buffers.effect_relation_signals.append(
        EffectRelationSignal.pending_amendment(
            source_statute="2022/708",
            target_statute="2020/1233",
            target_title="New title",
            source_finding="new",
            target_resolution="target_instrument_resolved",
        )
    )
    builder = ProcessResultBuilder(
        amendment_id="2022/708",
        buffers=buffers,
        migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0,
        sinks=ProcessCompatSinks(
            failed_ops_out=None,
            source_pathologies_out=None,
            elaboration_observations_out=None,
            sparse_slot_bindings_out=None,
            sparse_leftovers_out=None,
            commencement_expiry_overrides_out=None,
            mutation_events_out=None,
            mutation_invariant_reports_out=None,
        ),
        target_statute="2011/1552",
    )

    with pytest.raises(ValueError, match="conflicting duplicate relation_id"):
        builder.build(output_state="state")


def test_frontend_normalization_preserves_phase_effect_relation_lane() -> None:
    instrument = SourceInstrumentRef(instrument_id="2024/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    effect = EffectRef(effect_id="effect:1", source_instrument=instrument)
    relation = EffectRelation(
        relation_id="relation:1",
        kind="extends_effect_expiry",
        source_provision=witness,
        target_effect=effect,
    )
    lifecycle = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:1",
        kind="change_effect_expiry",
        source_provision=witness,
        effect=effect,
        relation=relation,
        expires="2025-01-01",
    )

    class SourceModel:
        def normalize_and_compile_ops(self, **_kwargs: object) -> PhaseResult[list[object]]:
            return PhaseResult(
                output=[],
                source_effects=(effect,),
                effect_relations=(relation,),
                effect_lifecycle_events=(lifecycle,),
            )

    result = ProcessFrontendNormalizationContext(
        johto="",
        parse_result=parse_clause(""),
        source_model=cast(Any, SourceModel()),
        state=object(),
        base_ir=None,
        amendment_id="2024/1",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="1990/1",
        strict_profile=None,
        regex_recognition_coverage_out=None,
        normalize_and_compile_ops=lambda **_kwargs: None,
    ).run()

    assert result.source_effects == (effect,)
    assert result.effect_relations == (relation,)
    assert result.effect_lifecycle_events == (lifecycle,)


def test_process_compile_signals_rejects_conflicting_source_effect_id() -> None:
    existing = EffectRef(
        effect_id="effect:duplicate",
        source_instrument=SourceInstrumentRef(instrument_id="2024/1"),
        target_statute="parent-a",
    )
    conflicting = EffectRef(
        effect_id="effect:duplicate",
        source_instrument=SourceInstrumentRef(instrument_id="2024/1"),
        target_statute="parent-b",
    )
    process_findings: list[Finding] = []

    def record_process_finding(**kwargs: object) -> Finding:
        finding = Finding(
            kind=str(kwargs.get("kind") or ""),
            role="obligation",
            stage="test",
            detail={},
            blocking=True,
        )
        process_findings.append(finding)
        return finding

    context = ProcessCompileSignalsContext(
        amendment_id="2024/1",
        parent_id="1990/1",
        resolved=[],
        compile_result=PhaseResult(output=[], source_effects=(conflicting,)),
        temporal_authority=_nonqualifying_temporal_authority(),
        amendment_temporal_events=[],
        source_effects=[existing],
        effect_relations=[],
        effect_lifecycle_events=[],
        source_pathologies=[],
        elaboration_observations=[],
        sparse_slot_bindings=[],
        sparse_leftovers=[],
        process_findings=process_findings,
        record_finding=record_process_finding,
    )

    with pytest.raises(ValueError, match="conflicting duplicate effect_id"):
        context.project()


def test_process_compile_signals_rejects_untyped_source_pathology_detail() -> None:
    context = ProcessCompileSignalsContext(
        amendment_id="2024/1",
        parent_id="1990/1",
        resolved=[],
        compile_result=PhaseResult(
            output=[],
            findings=(
                Finding(
                    kind="ELAB.SOURCE_PATHOLOGY",
                    role="observation",
                    stage="elaboration",
                    source_statute="2024/1",
                    detail={
                        "code": 1,
                        "message": "preserve the source witness",
                        "target_unit_kind": "",
                    },
                ),
            ),
        ),
        temporal_authority=_nonqualifying_temporal_authority(),
        amendment_temporal_events=[],
        source_effects=[],
        effect_relations=[],
        effect_lifecycle_events=[],
        source_pathologies=[],
        elaboration_observations=[],
        sparse_slot_bindings=[],
        sparse_leftovers=[],
        process_findings=[],
        record_finding=lambda **_kwargs: Finding(
            kind="test.unused",
            role="observation",
            stage="test",
            detail={},
        ),
    )

    with pytest.raises(TypeError, match=SOURCE_PATHOLOGY_INTERNAL_DETAIL_RULE_ID):
        context.project()


def test_process_compile_signals_defers_temporal_lifecycle_until_canonical_ops() -> None:
    target = LegalAddress(path=(("section", "4 a"),))
    instrument = SourceInstrumentRef(instrument_id="2020/1")
    witness = SourceProvisionRef(
        instrument=instrument,
        path=("phase", "effect"),
        rule_id="test.phase_source_effect",
    )
    phase_effect = EffectRef(
        effect_id="phase-effect:2020/1:custom",
        source_instrument=instrument,
        target_statute="1990/1",
        target_address=target,
        projection_group_id="g:phase-custom",
        source_provision=witness,
    )
    temporal = TemporalEvent(
        event_id="fi-temporal:2020/1:custom:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="1990/1",
            exact_addresses=(target,),
        ),
        expires="2022-01-01",
        source=OperationSource(statute_id="2020/1"),
        group_id="g:phase-custom",
    )
    source_effects: list[EffectRef] = []
    lifecycle_events: list[EffectLifecycleEvent] = []

    context = ProcessCompileSignalsContext(
        amendment_id="2020/1",
        parent_id="1990/1",
        resolved=[],
        compile_result=PhaseResult(
            output=[],
            temporal_events=(temporal,),
            source_effects=(phase_effect,),
        ),
        temporal_authority=_nonqualifying_temporal_authority(),
        amendment_temporal_events=[],
        source_effects=source_effects,
        effect_relations=[],
        effect_lifecycle_events=lifecycle_events,
        source_pathologies=[],
        elaboration_observations=[],
        sparse_slot_bindings=[],
        sparse_leftovers=[],
        process_findings=[],
        record_finding=lambda **_kwargs: Finding(
            kind="test.unused",
            role="obligation",
            stage="test",
            detail={},
            blocking=True,
        ),
    )

    context.project()

    assert source_effects == [phase_effect]
    assert lifecycle_events == []
    assert context.amendment_temporal_events == [temporal]


def test_build_finland_effect_lifecycle_merges_final_graph_lanes(monkeypatch) -> None:
    instrument = SourceInstrumentRef(instrument_id="2024/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    relation = EffectRelation(
        relation_id="relation:shared",
        kind="modifies_effect",
        source_provision=witness,
        target_instrument=instrument,
    )
    lifecycle = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:shared",
        kind="unresolved_effect_target",
        source_provision=witness,
        relation=relation,
        executable=False,
    )

    monkeypatch.setattr(
        elp,
        "_relations_from_lifecycle_overrides",
        lambda *_args, **_kwargs: (relation,),
    )
    monkeypatch.setattr(
        elp,
        "_relations_from_signals",
        lambda *_args, **_kwargs: (relation,),
    )
    monkeypatch.setattr(
        elp,
        "_lifecycle_from_temporal_events",
        lambda *_args, **_kwargs: (lifecycle,),
    )
    monkeypatch.setattr(
        elp,
        "_lifecycle_events_from_lifecycle_overrides",
        lambda *_args, **_kwargs: (lifecycle,),
    )
    monkeypatch.setattr(
        elp,
        "_lifecycle_events_from_resolved_signal_relations",
        lambda *_args, **_kwargs: (),
    )
    monkeypatch.setattr(
        elp,
        "_lifecycle_events_from_unresolved_signal_relations",
        lambda *_args, **_kwargs: (),
    )
    monkeypatch.setattr(
        elp,
        "_unresolved_lifecycle_from_relation_signals",
        lambda *_args, **_kwargs: (),
    )

    _effects, relations, lifecycle_events = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
    )

    assert relations == (relation,)
    assert lifecycle_events == (lifecycle,)


def test_build_finland_effect_lifecycle_rejects_conflicting_final_graph_lanes(
    monkeypatch,
) -> None:
    instrument = SourceInstrumentRef(instrument_id="2024/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    relation = EffectRelation(
        relation_id="relation:shared",
        kind="modifies_effect",
        source_provision=witness,
        target_instrument=instrument,
    )
    conflicting_relation = EffectRelation(
        relation_id="relation:shared",
        kind="modifies_effect",
        source_provision=witness,
        target_instrument=instrument,
        detail={"note": "conflict"},
    )

    monkeypatch.setattr(
        elp,
        "_relations_from_lifecycle_overrides",
        lambda *_args, **_kwargs: (relation,),
    )
    monkeypatch.setattr(
        elp,
        "_relations_from_signals",
        lambda *_args, **_kwargs: (conflicting_relation,),
    )

    with pytest.raises(ValueError, match="conflicting duplicate relation_id"):
        build_finland_effect_lifecycle(
            target_statute="1990/1",
            canonical_ops=(),
            temporal_events=(),
        )
