"""Promotion and core-PIT integration tests for Japan commencement events."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import cast

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.commencement import (
    JPCommencementRule,
    JPCommencementSourceFact,
    JPTemporalAssessment,
    JPTemporalBranch,
)
from lawvm.japan.dossier import build_quote_dossier
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_exact_quote_clause, lower_japanese_clause
from lawvm.japan.replay import replay_japanese_operation
from lawvm.japan.target_resolution import (
    resolve_japanese_quote_target,
    resolve_japanese_structural_target,
)
from lawvm.japan.temporal_event import admit_japan_temporal_event
from lawvm.japan.temporal_join import (
    JPTemporalDependencyEdge,
    join_japan_temporal_dependency,
)


def _assessment(
    *,
    revision_id: str = "revision-1",
    kind: str = "fixed_date",
    status: str = "admitted",
    admitted_for_replay: bool = True,
    coordinate_only: bool = False,
    digest: str = "a" * 64,
    dependency_hint: str = "base-law",
) -> JPTemporalAssessment:
    effective = date(2024, 4, 1)
    dependency_hint_value = dependency_hint if kind == "dependent_date" else ""
    source_fact = JPCommencementSourceFact(
        kind=kind,
        effective_date=effective,
        source_span=JPSourceSpan(f"unit:{revision_id}", 0, 8),
        source_text="施行期日",
        dependency_hint=dependency_hint_value,
    )
    branch = JPTemporalBranch(
        branch_id="branch-1",
        kind=kind,
        effective_date=effective,
        source_fact=source_fact,
        status=status,
        dependency=dependency_hint_value,
        witness_source_locator="jp://house/commencement-1",
        witness_source_digest=digest,
    )
    return JPTemporalAssessment(
        revision_id=revision_id,
        rule=JPCommencementRule(
            kind=kind,
            effective_date=effective,
            source_text="施行期日",
        ),
        admitted_for_replay=admitted_for_replay,
        coordinate_only=coordinate_only,
        source_facts=(source_fact,),
        branches=(branch,),
        branch_selection="admitted_source_witness",
    )


def test_admitted_japan_branch_promotes_to_exact_core_event() -> None:
    result = admit_japan_temporal_event(
        _assessment(),
        operation_id="jp-op:clause-1",
        target_statute_id="target-law",
        source_statute_id="revision-1",
        event_id="jp-event:clause-1",
    )
    assert not result.residuals
    admission = result.value
    assert admission is not None
    assert admission.event.kind == "commence"
    assert admission.event.effective == "2024-04-01"
    assert admission.event.scope.target_statute == "target-law"
    assert admission.event.target_operation is not None
    assert admission.event.target_operation.operation_id == "jp-op:clause-1"
    assert admission.event.binding_mode is not None
    assert admission.event.binding_mode.value == "exact_operation"
    assert result.evidence.witnesses[0].digest is not None
    assert result.coverage.owned == 1


def test_revision_assessment_binds_amending_law_subject() -> None:
    assessment = _assessment(
        revision_id="401AC0000000001_20240101_501AC0000000001"
    )
    result = admit_japan_temporal_event(
        assessment,
        operation_id="jp-op:revision-subject",
        target_statute_id="target-law",
        source_statute_id="501AC0000000001",
        event_id="jp-event:revision-subject",
    )

    assert not result.residuals
    assert result.value is not None
    assert result.value.event.source is not None
    assert result.value.event.source.statute_id == "501AC0000000001"


def test_pending_branch_cannot_mint_core_event() -> None:
    result = admit_japan_temporal_event(
        _assessment(status="pending", admitted_for_replay=False, coordinate_only=True),
        operation_id="jp-op:clause-1",
        target_statute_id="target-law",
        source_statute_id="revision-1",
        event_id="jp-event:clause-1",
    )
    assert result.value is None
    assert result.coverage.residual == 1
    assert result.residuals[0].kind == "japan_temporal_core_event_assessment_not_admitted"


def test_dependent_branch_stays_blocked_without_a_core_dependency_permit() -> None:
    result = admit_japan_temporal_event(
        _assessment(kind="dependent_date"),
        operation_id="jp-op:clause-1",
        target_statute_id="target-law",
        source_statute_id="revision-1",
        event_id="jp-event:clause-1",
    )
    assert result.value is None
    assert result.residuals[0].kind == "japan_temporal_core_event_dependent_branch_unresolved"


def test_source_witnessed_dependent_join_promotes_to_exact_core_event() -> None:
    dependent = _assessment(
        revision_id="revision-dependent",
        kind="dependent_date",
        dependency_hint="revision-base",
        digest="a" * 64,
    )
    cited = _assessment(revision_id="revision-base", digest="b" * 64)
    edge = JPTemporalDependencyEdge(
        dependent_work_id="revision-dependent",
        dependency_work_id="revision-base",
        dependent_branch_id="branch-1",
        dependency_branch_id="branch-1",
        source_locator="jp://house/dependency-edge",
        source_digest="c" * 64,
    )
    joined = join_japan_temporal_dependency(
        dependent,
        cited,
        edge,
        date(2024, 4, 1),
    )
    assert not joined.residuals
    assert joined.value.status == "joined"

    admitted = admit_japan_temporal_event(
        dependent,
        operation_id="jp-op:dependent-1",
        target_statute_id="target-law",
        source_statute_id="revision-dependent",
        event_id="jp-event:dependent-1",
        dependency_assessment=cited,
        dependency_join=joined.value,
    )
    assert not admitted.residuals
    admission = admitted.value
    assert admission is not None
    assert admission.rule_id == "japan.temporal.dependency_core_event_admission.v1"
    assert admission.dependency_work_id == "revision-base"
    assert admission.dependency_branch_id == "branch-1"
    assert admission.dependency_source_digest == "b" * 64
    assert admission.dependent_branch_source_digest == "a" * 64
    assert admission.event.effective == "2024-04-01"
    assert len(admitted.evidence.witnesses) == 3
    assert admitted.coverage.owned == 3

    base = IRStatute(
        statute_id="target-law",
        title="試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="旧文言"),),
        ),
    )
    operation = LegalOperation(
        op_id="jp-op:dependent-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="新文言"),
        source=OperationSource(
            statute_id="revision-dependent",
            effective="2024-04-01",
        ),
    )
    compiled = compile_timelines_ex(
        base,
        [operation],
        base_date="2020-01-01",
        temporal_events=(admission.event,),
    )
    after = materialize_pit_ex(
        compiled.timelines,
        "2024-04-01",
        base=base,
    ).statute
    assert after.body.children[0].text == "新文言"


def test_dependent_core_event_rejects_join_edge_selection_drift() -> None:
    dependent = _assessment(
        revision_id="revision-dependent",
        kind="dependent_date",
        dependency_hint="revision-base",
    )
    cited = _assessment(revision_id="revision-base", digest="b" * 64)
    edge = JPTemporalDependencyEdge(
        dependent_work_id="revision-dependent",
        dependency_work_id="revision-base",
        dependent_branch_id="branch-1",
        dependency_branch_id="branch-1",
        source_locator="jp://house/dependency-edge",
        source_digest="c" * 64,
    )
    joined = join_japan_temporal_dependency(
        dependent,
        cited,
        edge,
        date(2024, 4, 1),
    )
    drifted = replace(joined.value, selected_dependency_branch_id="branch-drift")
    result = admit_japan_temporal_event(
        dependent,
        operation_id="jp-op:dependent-drift",
        target_statute_id="target-law",
        source_statute_id="revision-dependent",
        event_id="jp-event:dependent-drift",
        dependency_assessment=cited,
        dependency_join=drifted,
    )
    assert result.value is None
    assert result.residuals[0].kind == (
        "japan_temporal_dependency_core_event_edge_selection_mismatch"
    )


def test_core_event_requires_source_digest_and_exact_work_identity() -> None:
    missing_digest = admit_japan_temporal_event(
        _assessment(digest="not-a-digest"),
        operation_id="jp-op:clause-1",
        target_statute_id="target-law",
        source_statute_id="revision-1",
        event_id="jp-event:clause-1",
    )
    assert missing_digest.value is None
    assert missing_digest.residuals[0].kind == "japan_temporal_core_event_witness_incomplete"

    wrong_subject = admit_japan_temporal_event(
        _assessment(),
        operation_id="jp-op:clause-1",
        target_statute_id="target-law",
        source_statute_id="other-revision",
        event_id="jp-event:clause-1",
    )
    assert wrong_subject.value is None
    assert wrong_subject.residuals[0].kind == "japan_temporal_core_event_source_identity_mismatch"


def test_promoted_event_controls_shared_core_pit_materialization() -> None:
    base = IRStatute(
        statute_id="target-law",
        title="試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="旧文言"),),
        ),
    )
    operation = LegalOperation(
        op_id="jp-op:clause-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="新文言"),
        source=OperationSource(statute_id="revision-1"),
    )
    admission = admit_japan_temporal_event(
        _assessment(),
        operation_id=operation.op_id,
        target_statute_id=base.statute_id,
        source_statute_id="revision-1",
        event_id="jp-event:clause-1",
    )
    assert not admission.residuals
    assert admission.value is not None
    compiled = compile_timelines_ex(
        base,
        [operation],
        base_date="2020-01-01",
        temporal_events=(admission.value.event,),
    )
    before = materialize_pit_ex(
        compiled.timelines,
        "2024-03-31",
        base=base,
    ).statute
    after = materialize_pit_ex(
        compiled.timelines,
        "2024-04-01",
        base=base,
    ).statute
    assert before.body.children[0].text == "旧文言"
    assert after.body.children[0].text == "新文言"


def test_production_lowerer_promotes_admitted_event_and_projects_it() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第五条中「旧文言」を「新文言」に改める。</p></body></html>".encode(),
        locator="jp://test/temporal-event-lowerer.html",
        artifact_id="temporal-event-lowerer",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    statute = IRStatute(
        statute_id="target-law",
        title="試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="旧文言"),),
        ),
    )
    resolution = resolve_japanese_quote_target(statute, clause)
    assert resolution.value.status == "resolved"
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        _assessment(),
        target_statute_id=statute.statute_id,
        amending_statute_id="revision-1",
        amending_title="改正法",
    )
    assert not lowered.residuals
    assert lowered.value.operation is not None
    event_admission = lowered.value.temporal_event
    assert event_admission is not None
    assert event_admission.event.target_operation is not None
    assert (
        event_admission.event.target_operation.operation_id
        == lowered.value.operation.op_id
    )

    replay = replay_japanese_operation(statute, lowered.value.operation)
    dossier = build_quote_dossier(
        edge_id="jp-edge:temporal-event-lowerer",
        manifestation=manifestation,
        clause=clause,
        resolution=resolution.value,
        temporal=_assessment(),
        lowered=lowered.value,
        replay=replay,
    )
    projection = cast(dict[str, object], dossier.as_dict()["lowered"])
    temporal_event = cast(dict[str, object], projection["temporal_event"])
    assert temporal_event["event_id"] == "jp-event:" + clause.clause_id


def test_production_structural_lowerer_promotes_admitted_event() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第七条を次のように改める。</p>"
        "<p>第七条　置換本文。</p></body></html>".encode(),
        locator="jp://test/temporal-event-structural.html",
        artifact_id="temporal-event-structural",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    statute = IRStatute(
        statute_id="target-law",
        title="試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="7", text="旧本文"),),
        ),
    )
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        _assessment(),
        target_statute_id=statute.statute_id,
        amending_statute_id="revision-1",
    )
    assert not lowered.residuals
    assert lowered.value.operation is not None
    assert lowered.value.operation.action is StructuralAction.REPLACE
    assert lowered.value.temporal_event is not None


def test_production_lowerer_keeps_dependent_event_branch_as_residual() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第五条中「旧文言」を「新文言」に改める。</p></body></html>".encode(),
        locator="jp://test/temporal-event-dependent.html",
        artifact_id="temporal-event-dependent",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    statute = IRStatute(
        statute_id="target-law",
        title="試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="旧文言"),),
        ),
    )
    resolution = resolve_japanese_quote_target(statute, clause)
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        _assessment(kind="dependent_date"),
        target_statute_id=statute.statute_id,
        amending_statute_id="revision-1",
    )
    # The typed operation candidate remains visible for accounting, but the
    # dependent branch cannot mint the core temporal event needed for PIT.
    assert lowered.value.operation is not None
    assert lowered.value.temporal_event is None
    assert any(
        item.kind == "japan_temporal_core_event_dependent_branch_unresolved"
        and item.blocking
        for item in lowered.residuals
    )


def test_production_lowerer_promotes_source_witnessed_dependent_event() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第五条中「旧文言」を「新文言」に改める。</p></body></html>".encode(),
        locator="jp://test/temporal-event-dependent-promoted.html",
        artifact_id="temporal-event-dependent-promoted",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    statute = IRStatute(
        statute_id="target-law",
        title="試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="旧文言"),),
        ),
    )
    resolution = resolve_japanese_quote_target(statute, clause)
    dependent = _assessment(
        revision_id="revision-dependent",
        kind="dependent_date",
        dependency_hint="revision-base",
    )
    cited = _assessment(revision_id="revision-base", digest="b" * 64)
    edge = JPTemporalDependencyEdge(
        dependent_work_id="revision-dependent",
        dependency_work_id="revision-base",
        dependent_branch_id="branch-1",
        dependency_branch_id="branch-1",
        source_locator="jp://house/dependency-edge",
        source_digest="c" * 64,
    )
    joined = join_japan_temporal_dependency(
        dependent,
        cited,
        edge,
        date(2024, 4, 1),
    )
    assert not joined.residuals

    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        dependent,
        target_statute_id=statute.statute_id,
        amending_statute_id="revision-dependent",
        dependency_assessment=cited,
        dependency_join=joined.value,
    )
    assert not lowered.residuals
    assert lowered.value.operation is not None
    assert lowered.value.temporal_event is not None
    assert (
        lowered.value.temporal_event.rule_id
        == "japan.temporal.dependency_core_event_admission.v1"
    )
