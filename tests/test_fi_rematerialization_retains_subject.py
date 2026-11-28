"""Synthetic: rematerialization reuses the original subject or refuses a rebuild.

This is not a reader cutover and it does not delete the materialization cache.
A retained required-effect influence account is not replaced by a clean rebuild.
"""

from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.stage_result import Residual, StageResult, not_asserted_coverage
from lawvm.core.timeline_results import TimelineRequiredEffectInfluenceAccount
from lawvm.finland.replay_products import (
    FiMaterializedTimelinePopulationProjection,
    ReplayProducts,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.transition_graph_replay import (
    FiRematerializationSubjectRefusal,
    materialize_fi_transition_graph_tree,
)
from lawvm.substrate.transition_graph_replay import ReplayBundle, ReplayMaterializationCache
from lawvm.tools.certificate_bundle import (
    BundleSelfCheckError,
    BundleSpecError,
    _fi_materialization_stage,
    _require_clean_materialization_stage,
)

_AS_OF = "2026-01-26"
_OTHER_AS_OF = "2020-01-01"
_DIFFERENT_SUBJECT = (
    "the rematerialization will not rebuild a different subject while "
    "required-effect influence is retained"
)
_NONPOSITIVE = (
    "the transition-graph tree will not project a nonpositive "
    "influence-bearing materialization as the legal tree"
)


class _RejectingCtx:
    """Any attribute read means the rebuild path ran."""

    def __getattribute__(self, name: str) -> object:
        raise AssertionError(f"rebuild touched ctx.{name}")


def _population(as_of: str = _AS_OF) -> FiMaterializedTimelinePopulationProjection:
    return FiMaterializedTimelinePopulationProjection(
        work_id="synthetic-work",
        query_type="governing",
        as_of=as_of,
        branch_id="actual",
        language_id="fi",
        timelines=(),
        timeline_context_root="synthetic-timeline-context",
        migration_context_root="synthetic-migration-context",
        source_policy_id="synthetic-source-policy",
        lineage_mode="unavailable",
        lineage_reason="synthetic unavailable population",
        pit_input_source="unavailable",
        pit_input_adjustment="none",
        available=False,
        unavailable_reason="synthetic population is unavailable",
    )


def _influence() -> TimelineRequiredEffectInfluenceAccount:
    return TimelineRequiredEffectInfluenceAccount(
        affected_work_id="synthetic-work",
        influences=(),
    )


def _stage(*, violation: int = 1, blocking: bool = False) -> StageResult[IRStatute]:
    residuals = ()
    if blocking:
        residuals = (
            Residual(kind="synthetic", reason="synthetic blocking residual"),
        )
    return cast(
        StageResult[IRStatute],
        StageResult(
            value=None,
            coverage=not_asserted_coverage(unit="synthetic", violation=violation),
            residuals=residuals,
        ),
    )


def _bundle(
    *,
    population: FiMaterializedTimelinePopulationProjection | None,
    influence: TimelineRequiredEffectInfluenceAccount | None,
    stage: StageResult[IRStatute] | None,
    ir: IRNode,
) -> ReplayBundle:
    state = ReplayState(ir=ir)
    products = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines=None,
        required_effect_influence_account=influence,
        materialized_timeline_population=population,
        materialization_stage=stage,
    )
    return ReplayBundle(
        statute_id="1/2000",
        engine_id="2000/1",
        title="synthetic",
        result=SimpleNamespace(products=products, ctx=_RejectingCtx()),
        lo_ops=[],
        timelines={},
        change_dates=[],
    )


def test_same_instant_certificate_keeps_violating_stage() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    stage = _stage(violation=1)
    bundle = _bundle(
        population=_population(),
        influence=_influence(),
        stage=stage,
        ir=ir,
    )

    retained = _fi_materialization_stage(bundle, _AS_OF, ReplayMaterializationCache())

    assert retained is stage
    assert retained.coverage.violation == 1
    with pytest.raises(BundleSelfCheckError):
        _require_clean_materialization_stage(retained)


def test_same_instant_tree_refuses_nonpositive_influence_without_ctx() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    bundle = _bundle(
        population=_population(),
        influence=_influence(),
        stage=_stage(violation=1),
        ir=ir,
    )

    with pytest.raises(FiRematerializationSubjectRefusal, match=_NONPOSITIVE):
        materialize_fi_transition_graph_tree(bundle, _AS_OF, ReplayMaterializationCache())


def test_different_instant_with_influence_refuses_without_rebuild() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    bundle = _bundle(
        population=_population(),
        influence=_influence(),
        stage=_stage(violation=1),
        ir=ir,
    )

    with pytest.raises(FiRematerializationSubjectRefusal, match=_DIFFERENT_SUBJECT):
        materialize_fi_transition_graph_tree(bundle, _OTHER_AS_OF, ReplayMaterializationCache())
    with pytest.raises(BundleSpecError, match=_DIFFERENT_SUBJECT):
        _fi_materialization_stage(bundle, _OTHER_AS_OF, ReplayMaterializationCache())


def test_same_instant_without_influence_reuses_ir_and_stage() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    stage = _stage(violation=1)
    bundle = _bundle(
        population=_population(),
        influence=None,
        stage=stage,
        ir=ir,
    )

    assert materialize_fi_transition_graph_tree(bundle, _AS_OF, ReplayMaterializationCache()) is ir
    assert _fi_materialization_stage(bundle, _AS_OF, ReplayMaterializationCache()) is stage


def test_missing_population_with_influence_refuses_without_rebuild() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    bundle = _bundle(
        population=None,
        influence=_influence(),
        stage=_stage(violation=1),
        ir=ir,
    )

    with pytest.raises(FiRematerializationSubjectRefusal, match=_DIFFERENT_SUBJECT):
        materialize_fi_transition_graph_tree(bundle, _AS_OF, ReplayMaterializationCache())
    with pytest.raises(BundleSpecError, match=_DIFFERENT_SUBJECT):
        _fi_materialization_stage(bundle, _AS_OF, ReplayMaterializationCache())


def test_same_instant_positive_influence_reuses_ir() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    stage = _stage(violation=0)
    bundle = _bundle(
        population=_population(),
        influence=_influence(),
        stage=stage,
        ir=ir,
    )

    assert materialize_fi_transition_graph_tree(bundle, _AS_OF, ReplayMaterializationCache()) is ir
    assert _fi_materialization_stage(bundle, _AS_OF, ReplayMaterializationCache()) is stage


def test_same_instant_blocking_residual_is_not_projected() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    stage = _stage(violation=0, blocking=True)
    bundle = _bundle(
        population=_population(),
        influence=_influence(),
        stage=stage,
        ir=ir,
    )

    with pytest.raises(FiRematerializationSubjectRefusal, match=_NONPOSITIVE):
        materialize_fi_transition_graph_tree(bundle, _AS_OF, ReplayMaterializationCache())
    assert _fi_materialization_stage(bundle, _AS_OF, ReplayMaterializationCache()) is stage


def test_same_instant_missing_stage_is_not_projected() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    bundle = _bundle(
        population=_population(),
        influence=_influence(),
        stage=None,
        ir=ir,
    )

    with pytest.raises(FiRematerializationSubjectRefusal, match=_NONPOSITIVE):
        materialize_fi_transition_graph_tree(bundle, _AS_OF, ReplayMaterializationCache())
    with pytest.raises(BundleSpecError, match="no materialization StageResult"):
        _fi_materialization_stage(bundle, _AS_OF, ReplayMaterializationCache())


def test_different_instant_without_influence_still_attempts_rebuild() -> None:
    ir = IRNode(kind=IRNodeKind.BODY, text="synthetic body")
    bundle = _bundle(
        population=_population(),
        influence=None,
        stage=_stage(violation=0),
        ir=ir,
    )

    with pytest.raises(AssertionError, match="rebuild touched ctx"):
        materialize_fi_transition_graph_tree(bundle, _OTHER_AS_OF, ReplayMaterializationCache())
    with pytest.raises(AssertionError, match="rebuild touched ctx"):
        _fi_materialization_stage(bundle, _OTHER_AS_OF, ReplayMaterializationCache())


def _rebuildable_bundle(lo_ops: list[LegalOperation], effective: str) -> ReplayBundle:
    """A bundle with no retained subject, so every instant is rebuilt."""
    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="2000/1",
        title="Synthetic rematerialization cache",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    state = ReplayState(ir=base_body)
    events = tuple(
        TemporalEvent(
            event_id=f"commence:{op.op_id}",
            kind="commence",
            scope=TemporalScope(target_statute=ctx.id, exact_addresses=(op.target,)),
            effective=effective,
            source=op.source,
            group_id=op.group_id,
        )
        for op in lo_ops
    )
    products = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines=None,
        temporal_events=events,
    )
    return ReplayBundle(
        statute_id="1/2000",
        engine_id="2000/1",
        title="synthetic",
        result=SimpleNamespace(products=products, ctx=ctx),
        lo_ops=lo_ops,
        timelines={},
        change_dates=[],
    )


def _replace_section_1(text: str) -> LegalOperation:
    return LegalOperation(
        op_id="replace-section-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        group_id="amendment-group",
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
        ),
        source=OperationSource(statute_id="2020/1"),
    )


def test_replay_materialization_cache_cold_warm_parity() -> None:
    """A warm rematerialization equals the cold one and a fresh cache's answer."""
    bundle = _rebuildable_bundle([_replace_section_1("updated")], "2020-01-01")
    cache = ReplayMaterializationCache()

    cold = materialize_fi_transition_graph_tree(bundle, "2021-01-01", cache)
    assert cache.entry_cache
    warm = materialize_fi_transition_graph_tree(bundle, "2021-01-01", cache)
    fresh = materialize_fi_transition_graph_tree(
        bundle, "2021-01-01", ReplayMaterializationCache()
    )
    assert cold == warm == fresh
    assert structural_subtree_hash(warm) == structural_subtree_hash(fresh)


def test_replay_materialization_cache_changed_instant_recomputes() -> None:
    """Changed premise: another instant never reuses the warm instant's tree."""
    bundle = _rebuildable_bundle([_replace_section_1("updated")], "2020-01-01")
    cache = ReplayMaterializationCache()
    after = materialize_fi_transition_graph_tree(bundle, "2021-01-01", cache)
    before = materialize_fi_transition_graph_tree(bundle, "2019-01-01", cache)

    assert before == materialize_fi_transition_graph_tree(
        bundle, "2019-01-01", ReplayMaterializationCache()
    )
    assert before != after

    cache.clear()
    assert cache.entry_cache == {}
    assert materialize_fi_transition_graph_tree(bundle, "2021-01-01", cache) == after
