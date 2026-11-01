"""Tests for CompileDossier — public top-level immutable compile dossier.

CompileDossier is the clean output dossier over PhaseResult/EffectIntent surfaces
defined in lawvm.core.compile_facade.

Run:
    uv run pytest tests/test_fi_compile_facade.py -v
"""
from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation, OperationSource, ProvisionTimeline, ProvisionVersion, ScopePredicate, StructuralAction, TextPatchSpec, TextSelector

from typing import Any, cast

import pytest

from lawvm.contracts import TransportEnvelope, ProcessingStatus
from lawvm.core.compile_facade import (
    CompileDossier,
    CompileValueUnavailable,
    CompilerService,
)
from lawvm.core.timeline_results import MaterializationResult
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    SourceInstrumentRef,
    SourceProvisionRef,
)
from lawvm.core.compile_result import (
    CanonicalBundle,
    CanonicalEffect,
    CompileVerdict,
    EffectGroup,
)
from lawvm.core.compile_views import (
    projection_rows_from_findings,
    quirks_used_from_findings,
    source_pathology_rows_from_findings,
    source_completeness_issues_from_findings,
    _QUIRKS_OBS_KINDS,
    _SOURCE_COMPLETENESS_OBS_KINDS,
    _SOURCE_COMPLETENESS_OBL_KINDS,
)
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import FacetKind, IRNodeKind, TextPatchKindEnum
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.phase_result import Finding, Observation, Obligation, PhaseResult, Violation
from lawvm.core.timeline import select_active_version
from lawvm.core.provenance import MigrationEvent
from lawvm.finland.strict_profile import FINLAND_INGESTION_V1

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _obs(kind: str, stage: str = "test_stage") -> Observation:
    return Observation(kind=kind, stage=stage, detail={})


def _obl(kind: str, stage: str = "test_stage", blocking: bool = True) -> Obligation:
    return Obligation(kind=kind, stage=stage, detail={}, blocking=blocking)


def _pr(
    output=...,
    observations=(),
    obligations=(),
    violations=(),
    migration_events=(),
    temporal_events=(),
):
    if output is ...:
        output = CanonicalBundle()
    return PhaseResult(
        output=output,
        findings=(
            tuple(
                Finding(
                    kind=obs.kind,
                    role="observation",
                    stage=obs.stage,
                    detail=dict(obs.detail),
                    source_statute=obs.source_statute,
                    blocking=False,
                )
                for obs in observations
            )
            + tuple(
                Finding(
                    kind=obl.kind,
                    role="obligation",
                    stage=obl.stage,
                    detail=dict(obl.detail),
                    blocking=obl.blocking,
                )
                for obl in obligations
            )
            + tuple(
                Finding(
                    kind=vio.kind,
                    role="violation",
                    stage=vio.stage,
                    detail=dict(vio.detail),
                    source_statute=vio.source_statute,
                    blocking=True,
                )
                for vio in violations
            )
        ),
        migration_events=tuple(migration_events),
        temporal_events=tuple(temporal_events),
    )


def _projection_rows(facade: CompileDossier) -> tuple[dict[str, object], ...]:
    return projection_rows_from_findings(facade.finding_ledger)


def _source_pathology_rows(facade: CompileDossier) -> tuple[dict[str, object], ...]:
    return source_pathology_rows_from_findings(facade.finding_ledger)


# ---------------------------------------------------------------------------
# Construction from PhaseResult
# ---------------------------------------------------------------------------

class TestFromPhaseResult:
    def test_compile_dossier_has_no_service_methods(self):
        """Same-wave deletion: result object is not a mixed service façade."""
        dossier = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle()),
            replay_mode="legal_pit",
        )
        for name in (
            "compile_timelines_ex",
            "compile_timeline_findings",
            "materialize_pit_ex",
            "materialize_pit_findings",
            "provision_lineage",
        ):
            assert not hasattr(dossier, name)
        assert isinstance(CompilerService(dossier=dossier), CompilerService)

    def test_empty_phase_result_produces_empty_available_facade(self):
        pr = _pr(output=CanonicalBundle())
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        assert facade.bundle.structural_ops == ()
        assert facade.finding_ledger == ()
        assert facade.replay_mode == "legal_pit"
        assert facade.strict_profile_name is None
        assert facade.value_availability == "available"
        assert facade.processing_status() == ProcessingStatus(kind="complete")

    def test_absent_output_is_value_unavailable_blocked_not_empty_success(self):
        """Strongest A3 falsifier: no output + no other blockers ≠ complete."""
        pr = _pr(output=None)
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        assert facade.value_availability == "unavailable"
        assert facade.has_blocking is True
        assert any(f.kind == "COMPILE.VALUE_UNAVAILABLE" for f in facade.finding_ledger)
        artifact = facade.to_wire_artifact()
        assert artifact.processing_status.kind == "blocked"
        assert "COMPILE.VALUE_UNAVAILABLE" in artifact.processing_status.blockers
        assert cast(Any, artifact.payload)["value_availability"] == "unavailable"

        empty_success = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle()),
            replay_mode="legal_pit",
        )
        assert empty_success.value_availability == "available"
        assert empty_success.processing_status().kind == "complete"
        assert cast(Any, empty_success.to_wire_artifact().payload)["value_availability"] == "available"
        assert artifact.processing_status != empty_success.to_wire_artifact().processing_status
        assert facade.dossier_identity() != empty_success.dossier_identity()
        assert cast(Any, artifact.payload)["dossier_identity"] != cast(
            Any, empty_success.to_wire_artifact().payload
        )["dossier_identity"]
        assert not hasattr(facade, "compile_timelines_ex")
        assert not hasattr(facade, "materialize_pit_ex")

    def test_unavailable_dossier_is_not_materialized_as_the_baseline(self, monkeypatch: pytest.MonkeyPatch):
        """Absent compiler output must not execute as an empty programme."""
        base = IRStatute(
            statute_id="audit:base",
            title="Audit Base",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Baseline source text."),),
            ),
        )
        dossier = CompileDossier.from_phase_result(
            PhaseResult(output=None),
            replay_mode="audit",
        )
        assert dossier.value_availability == "unavailable"
        assert dossier.has_blocking is True
        assert dossier.processing_status().kind == "blocked"

        def programme_must_not_run(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("unavailable placeholder programme was executed")

        monkeypatch.setattr(
            "lawvm.core.compile_facade._compile_timelines_ex",
            programme_must_not_run,
        )
        with pytest.raises(CompileValueUnavailable) as caught:
            CompilerService(dossier=dossier).materialize_pit_ex(
                base,
                "2020-01-02",
                base_date="2020-01-01",
                base_enacted_date="2020-01-01",
            )
        refusal = caught.value
        assert type(refusal) is CompileValueUnavailable
        assert refusal.reason == "COMPILE.VALUE_UNAVAILABLE"
        assert any(
            finding.kind == "COMPILE.VALUE_UNAVAILABLE" and finding.blocking
            for finding in refusal.findings
        )
        assert not hasattr(refusal, "statute")

    def test_available_empty_programme_still_materializes_baseline(self):
        """An explicit empty CanonicalBundle remains an available programme."""
        base = IRStatute(
            statute_id="audit:base",
            title="Audit Base",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Baseline source text."),),
            ),
        )
        dossier = CompileDossier.from_phase_result(
            PhaseResult(output=CanonicalBundle()),
            replay_mode="audit",
        )
        assert dossier.value_availability == "available"
        assert dossier.has_blocking is False
        result = CompilerService(dossier=dossier).materialize_pit_ex(
            base,
            "2020-01-02",
            base_date="2020-01-01",
            base_enacted_date="2020-01-01",
        )
        assert type(result) is MaterializationResult
        assert result.materialization_status == "materialized"
        assert result.issues == ()
        assert result.statute.statute_id == "audit:base"
        assert result.statute.body.children[0].text == "Baseline source text."

    def test_replay_mode_and_profile_name_stored(self):
        pr = _pr(output=CanonicalBundle())
        facade = CompileDossier.from_phase_result(
            pr,
            replay_mode="official_consolidation",
            strict_profile_name="finland_ingestion_v1",
        )
        assert facade.replay_mode == "official_consolidation"
        assert facade.strict_profile_name == "finland_ingestion_v1"

    def test_empty_replay_mode_is_rejected(self):
        # Any non-empty string is now accepted; core does not validate the
        # mode vocabulary (§1.5 boundary — frontends own mode semantics).
        with pytest.raises(ValueError, match="replay_mode"):
            CompileDossier.from_phase_result(_pr(output=CanonicalBundle()), replay_mode="")

    def test_arbitrary_replay_mode_is_accepted(self):
        # Non-Finland frontends must be able to use any non-empty mode string.
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle()),
            replay_mode="uk_snapshot",
        )
        assert facade.replay_mode == "uk_snapshot"

    def test_verdict_profile_must_match_explicit_strict_profile_name(self):
        verdict = CompileVerdict(
            mode="strict",
            profile=FINLAND_INGESTION_V1.name,
            verdict_status="strict_clean",
        )
        with pytest.raises(ValueError, match="verdict.profile must match"):
            CompileDossier.from_phase_result(
                _pr(output=CanonicalBundle()),
                replay_mode="legal_pit",
                strict_profile_name="different_profile",
                verdict=verdict,
            )

    def test_duplicate_findings_are_rejected(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        with pytest.raises(ValueError, match="must not contain duplicate findings"):
            CompileDossier.from_phase_result(
                _pr(output=CanonicalBundle(), observations=[obs, obs]),
                replay_mode="legal_pit",
            )

    def test_observations_propagated_from_phase_result(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        pr = _pr(observations=[obs])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert tuple(f.kind for f in facade.finding_ledger if f.role == "observation") == (obs.kind,)

    def test_obligations_propagated_from_phase_result(self):
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert tuple(f.kind for f in facade.finding_ledger if f.role == "obligation") == (obl.kind,)

    def test_violations_propagated_from_phase_result(self):
        vio = Violation(
            kind="RUNTIME.VIOLATION",
            stage="apply",
            detail={"message": "boom"},
            source_statute="2024/1",
        )
        pr = _pr(violations=[vio])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert tuple(f.kind for f in facade.finding_ledger if f.role == "violation") == (vio.kind,)

    def test_temporal_events_are_retained_on_public_facade(self):
        event = TemporalEvent(
            event_id="intent:1",
            kind="commence",
            scope=TemporalScope(target_statute="1991/1"),
            effective="2024-01-01",
            source=OperationSource(statute_id="2024/1", effective="2024-01-01"),
        )
        pr = _pr(output=CanonicalBundle(temporal_events=(event,)))
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert len(facade.bundle.temporal_events) == 1
        assert facade.bundle.temporal_events[0].kind == "commence"
        assert facade.bundle.temporal_events[0].source is not None
        assert facade.bundle.temporal_events[0].source.effective == "2024-01-01"

    def test_explicit_temporal_events_are_preserved(self):
        explicit = TemporalEvent(
            event_id="explicit:1",
            kind="expire",
            scope=TemporalScope(target_statute="1991/1"),
            source=OperationSource(statute_id="2025/1", expires="2025-12-31"),
        )
        pr = PhaseResult(
            output=CanonicalBundle(temporal_events=(explicit,)),
        )

        facade = CompileDossier.from_phase_result(cast(Any, pr), replay_mode="legal_pit")

        assert facade.bundle.temporal_events == (explicit,)

    def test_phase_result_effect_lifecycle_side_channels_are_preserved(self):
        instrument = SourceInstrumentRef(instrument_id="2024/1")
        witness = SourceProvisionRef(instrument=instrument, path=("1",))
        target_effect = EffectRef(effect_id="effect:1", source_instrument=instrument)
        relation = EffectRelation(
            relation_id="relation:1",
            kind="modifies_effect",
            source_provision=witness,
            target_instrument=instrument,
        )
        event = EffectLifecycleEvent(
            lifecycle_event_id="lifecycle:1",
            kind="unresolved_effect_target",
            source_provision=witness,
            relation=relation,
            executable=False,
        )
        pr = PhaseResult(
            output=CanonicalBundle(
                source_effects=(target_effect,),
                effect_relations=(relation,),
                effect_lifecycle_events=(event,),
            ),
        )

        facade = CompileDossier.from_phase_result(cast(Any, pr), replay_mode="legal_pit")

        assert facade.bundle.source_effects == (target_effect,)
        assert facade.bundle.effect_relations == (relation,)
        assert facade.bundle.effect_lifecycle_events == (event,)

    def test_canonical_bundle_output_rejects_duplicate_temporal_events(self):
        explicit = TemporalEvent(
            event_id="explicit:1",
            kind="expire",
            scope=TemporalScope(target_statute="1991/1"),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        pr = PhaseResult(
            output=CanonicalBundle(temporal_events=(explicit,)),
            temporal_events=(explicit,),
        )

        with pytest.raises(TypeError, match="canonical bundle owns temporal events"):
            CompileDossier.from_phase_result(cast(Any, pr), replay_mode="legal_pit")

    def test_canonical_bundle_output_rejects_duplicate_effect_lifecycle_side_channels(self):
        instrument = SourceInstrumentRef(instrument_id="2024/1")
        witness = SourceProvisionRef(instrument=instrument, path=("1",))
        target_effect = EffectRef(effect_id="effect:1", source_instrument=instrument)
        relation = EffectRelation(
            relation_id="relation:1",
            kind="modifies_effect",
            source_provision=witness,
            target_instrument=instrument,
        )
        event = EffectLifecycleEvent(
            lifecycle_event_id="lifecycle:1",
            kind="unresolved_effect_target",
            source_provision=witness,
            relation=relation,
            executable=False,
        )

        with pytest.raises(TypeError, match="canonical bundle owns source effects"):
            CompileDossier.from_phase_result(
                PhaseResult(
                    output=CanonicalBundle(source_effects=(target_effect,)),
                    source_effects=(target_effect,),
                ),
                replay_mode="legal_pit",
            )
        with pytest.raises(TypeError, match="canonical bundle owns effect relations"):
            CompileDossier.from_phase_result(
                PhaseResult(
                    output=CanonicalBundle(
                        source_effects=(target_effect,),
                        effect_relations=(relation,),
                    ),
                    effect_relations=(relation,),
                ),
                replay_mode="legal_pit",
            )
        with pytest.raises(TypeError, match="canonical bundle owns effect lifecycle events"):
            CompileDossier.from_phase_result(
                PhaseResult(
                    output=CanonicalBundle(
                        source_effects=(target_effect,),
                        effect_relations=(relation,),
                        effect_lifecycle_events=(event,),
                    ),
                    effect_lifecycle_events=(event,),
                ),
                replay_mode="legal_pit",
            )

    def test_facade_exposes_bundle_temporal_and_migration_summaries(self):
        migration_event = MigrationEvent(
            event_id="mig:summary",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "1"),)),
            to_address=LegalAddress(path=(("section", "1a"),)),
            effective="2024-01-01",
        )
        activation_rule = ActivationRule(kind="fixed_date", effective_date="2024-01-01")
        temporal_event = TemporalEvent(
            event_id="temp:summary",
            kind="commence",
            scope=TemporalScope(target_statute="1991/1"),
            activation_rule=activation_rule,
            source=OperationSource(statute_id="2024/1", title="Summary source", enacted="2024-01-01"),
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                migration_events=(migration_event,),
                temporal_events=(temporal_event,),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        assert facade.migration_event_kinds == ("renumber",)
        assert facade.temporal_event_kinds == ("commence",)
        assert facade.temporal_events_with_activation_rules == 1
        assert facade.temporal_events_with_source == 1
        assert facade.temporal_event_activation_rule_kinds == ("fixed_date",)

    def test_facade_compile_timelines_ex_preserves_timeline_issues(self):
        base = IRStatute(
            statute_id="test/facade-issues",
            title="Facade issue preservation",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        )
        target = LegalAddress(path=(("section", "9"),))
        op = LegalOperation(
            op_id="insert-missing-payload",
            sequence=1,
            action=StructuralAction.INSERT,
            target=target,
            payload=None,
            source=OperationSource(
                statute_id="2020/9",
                enacted="2020-01-01",
                effective="2020-01-01",
            ),
            group_id="g:facade-issues",
        )
        temporal_event = TemporalEvent(
            event_id="ev:facade-issues",
            group_id="g:facade-issues",
            kind="commence",
            effective="2020-01-01",
            activation_rule=ActivationRule(kind="fixed_date", effective_date="2020-01-01"),
            scope=TemporalScope(target_statute="test/facade-issues"),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=(temporal_event,))),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).compile_timelines_ex(base, base_date="2000-01-01")

        assert any(issue.kind == "missing_insert_payload" for issue in result.issues)
        assert target not in result.timelines or len(result.timelines[target].versions) == 0
        assert result.input_account is not None
        assert result.input_account.base_statute_id == "test/facade-issues"
        assert result.input_account.base_date == "2000-01-01"
        assert result.input_account.operation_count == 1
        assert result.input_account.temporal_event_count == 1
        assert result.input_account.migration_event_count == 0
        assert result.input_account.complete
        assert result.input_account.to_wire()["replay_authorized"] is False
        assert result.input_account.account_root.startswith("sha256:")

        unrooted_label_result = CompilerService(dossier=facade).compile_timelines_ex(
            base,
            base_date="2000-01-01",
            label_norm=lambda label: label,
        )
        assert unrooted_label_result.input_account is not None
        assert not unrooted_label_result.input_account.complete
        assert any(
            residual.code == "TIMELINE_INPUT_LABEL_NORMALIZATION_UNROOTED"
            for residual in unrooted_label_result.input_account.residuals
        )

    def test_facade_compile_timelines_ex_preserves_missing_replace_target_issue(self):
        base = IRStatute(
            statute_id="test/facade-missing-replace-target",
            title="Facade missing replace target",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        )
        target = LegalAddress(path=(("section", "9"),))
        op = LegalOperation(
            op_id="replace-missing-target",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            payload=IRNode(kind=IRNodeKind.SECTION, label="9", text="Replacement"),
            source=OperationSource(
                statute_id="2020/9",
                enacted="2020-01-01",
                effective="2020-01-01",
            ),
            group_id="g:facade-missing-replace-target",
        )
        temporal_event = TemporalEvent(
            event_id="ev:facade-missing-replace-target",
            group_id="g:facade-missing-replace-target",
            kind="commence",
            effective="2020-01-01",
            activation_rule=ActivationRule(kind="fixed_date", effective_date="2020-01-01"),
            scope=TemporalScope(target_statute="test/facade-missing-replace-target"),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=(temporal_event,))),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).compile_timelines_ex(base, base_date="2000-01-01")

        assert any(issue.kind == "missing_replace_target" for issue in result.issues)
        assert target not in result.timelines or len(result.timelines[target].versions) == 0
        artifact = result.to_wire_artifact(producer="tests.compile_dossier", version="wire-1")
        payload = cast(Any, artifact.payload)
        assert artifact.schema == "lawvm.timeline_compilation_result"
        assert artifact.processing_status == ProcessingStatus(
            kind="partial",
            blockers=("timeline.missing_replace_target",),
        )
        assert payload["issues"][0]["rule_id"] == "timeline.missing_replace_target"
        assert payload["issues"][0]["phase"] == "timeline"
        assert payload["issues"][0]["strict_disposition"] == "block"
        assert payload["issues"][0]["quirks_disposition"] == "record"
        projected = CompilerService(dossier=facade).compile_timeline_findings(base, base_date="2000-01-01")
        assert len(projected) == 1
        assert projected[0].kind == "TIME.TIMELINE_EXECUTION_ISSUE"
        assert projected[0].role == "obligation"
        assert projected[0].blocking is True
        assert projected[0].detail["rule_id"] == "timeline.missing_replace_target"
        assert projected[0].detail["strict_disposition"] == "block"
        assert projection_rows_from_findings(projected)[0]["kind"] == "TIME.TIMELINE_EXECUTION_ISSUE"

    def test_compile_timeline_findings_preserves_nonblocking_same_day_issue(self):
        base = IRStatute(
            statute_id="test/facade-same-day",
            title="Facade same-day issue",
            body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        )
        target = LegalAddress(path=(("section", "1"),))
        op = LegalOperation(
            op_id="same-day-replace",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            source=OperationSource(statute_id="2020/10", enacted="2020-01-01"),
            group_id="g:facade-same-day",
        )
        temporal_events = (
            TemporalEvent(
                event_id="ev:facade-same-day-commence",
                group_id="g:facade-same-day",
                kind="commence",
                effective="2020-01-01",
                activation_rule=ActivationRule(kind="fixed_date", effective_date="2020-01-01"),
                scope=TemporalScope(target_statute="test/facade-same-day"),
                source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
            ),
            TemporalEvent(
                event_id="ev:facade-same-day-expire",
                group_id="g:facade-same-day",
                kind="expire",
                expires="2020-01-01",
                scope=TemporalScope(target_statute="test/facade-same-day"),
                source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
            ),
        )
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=temporal_events)),
            replay_mode="legal_pit",
        )

        projected = CompilerService(dossier=facade).compile_timeline_findings(base, base_date="2000-01-01")

        assert len(projected) == 1
        assert projected[0].kind == "TIME.EMPTY_SAME_DAY_INTERVAL"
        assert projected[0].role == "observation"
        assert projected[0].blocking is False
        assert projected[0].detail["rule_id"] == "timeline.empty_same_day_interval"
        assert projected[0].detail["strict_disposition"] == "record"

    def test_facade_compile_timelines_ex_preserves_unsupported_facet_target_issue(self):
        base = IRStatute(
            statute_id="test/facade-facet-issue",
            title="Facade facet issue preservation",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
            ),
        )
        target = LegalAddress(path=(("section", "1"),), special=FacetKind.HEADING)
        facade = CompileDossier(
            bundle=CanonicalBundle(
                structural_ops=(
                    LegalOperation(
                        op_id="facet-op",
                        sequence=1,
                        action=StructuralAction.HEADING_REPLACE,
                        target=target,
                        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
                        source=OperationSource(statute_id="2024/1"),
            ),
                ),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).compile_timelines_ex(base, base_date="2000-01-01")

        assert any(issue.kind == "unsupported_facet_target" for issue in result.issues)

    def test_facade_compile_timelines_ex_preserves_unsupported_text_action_issue(self):
        base = IRStatute(
            statute_id="test/facade-text-issue",
            title="Facade text issue preservation",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
            ),
        )
        target = LegalAddress(path=(("section", "1"),))
        facade = CompileDossier(
            bundle=CanonicalBundle(
                structural_ops=(
                    LegalOperation(
                        op_id="text-repeal-op",
                        sequence=1,
                        action=StructuralAction.TEXT_PATCH,
                        # DELETE-kind = the former TEXT_REPEAL (§2.1 O6), which the
                        # node timeline lane still rejects as unsupported.
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.DELETE,
                            selector=TextSelector(match_text="x"),
                        ),
                        target=target,
                        group_id="g:text-repeal",
                        source=OperationSource(statute_id="2024/2"),
                    ),
                ),
                temporal_events=(
                    TemporalEvent(
                        event_id="temp:text-repeal",
                        kind="commence",
                        group_id="g:text-repeal",
                        scope=TemporalScope(target_statute="test/facade-text-issue"),
                        effective="2001-01-01",
                        activation_rule=ActivationRule(
                            kind="fixed_date",
                            effective_date="2001-01-01",
                        ),
                        source=OperationSource(
                            statute_id="2020/1",
                            effective="2020-01-01",
                        ),
                    ),
                ),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).compile_timelines_ex(base, base_date="2000-01-01")

        assert any(issue.kind == "unsupported_text_action" for issue in result.issues)

    def test_facade_provision_lineage_uses_bundle_migration_events(self):
        old_addr = LegalAddress(path=(("section", "1"),))
        new_addr = LegalAddress(path=(("section", "1a"),))
        migration_event = MigrationEvent(
            event_id="mig:facade:1",
            kind="renumber",
            from_address=old_addr,
            to_address=new_addr,
            effective="2020-01-01",
        )
        version = ProvisionVersion(
            effective="2020-01-01",
            enacted="2020-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1a", text="1a"),
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                migration_events=(migration_event,),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )
        timelines = {new_addr: ProvisionTimeline(address=new_addr, versions=[version])}

        assert CompilerService(dossier=facade).provision_lineage(timelines, old_addr) == [version]

    def test_facade_provision_lineage_concatenates_migration_chain(self):
        old_addr = LegalAddress(path=(("section", "1"),))
        mid_addr = LegalAddress(path=(("section", "1a"),))
        new_addr = LegalAddress(path=(("section", "1aa"),))
        first = MigrationEvent(
            event_id="mig:facade:chain:1",
            kind="renumber",
            from_address=old_addr,
            to_address=mid_addr,
            effective="2020-01-01",
        )
        second = MigrationEvent(
            event_id="mig:facade:chain:2",
            kind="renumber",
            from_address=mid_addr,
            to_address=new_addr,
            effective="2021-01-01",
        )
        old_v = ProvisionVersion(
            effective="2019-01-01",
            enacted="2018-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),
        )
        mid_v = ProvisionVersion(
            effective="2020-01-01",
            enacted="2020-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1a", text="mid"),
        )
        new_v = ProvisionVersion(
            effective="2021-01-01",
            enacted="2021-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1aa", text="new"),
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                migration_events=(first, second),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )
        timelines = {
            old_addr: ProvisionTimeline(address=old_addr, versions=[old_v]),
            mid_addr: ProvisionTimeline(address=mid_addr, versions=[mid_v]),
            new_addr: ProvisionTimeline(address=new_addr, versions=[new_v]),
        }

        assert CompilerService(dossier=facade).provision_lineage(timelines, old_addr) == [old_v, mid_v, new_v]

    def test_bundle_migration_events_are_canonicalized_on_ingest(self) -> None:
        first = MigrationEvent(
            event_id="mig:facade:late",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "2"),)),
            to_address=LegalAddress(path=(("section", "2a"),)),
            effective="2021-01-01",
            source_statute="2021/1",
        )
        second = MigrationEvent(
            event_id="mig:facade:early",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "1"),)),
            to_address=LegalAddress(path=(("section", "1a"),)),
            effective="2020-01-01",
            source_statute="2020/1",
        )
        facade = CompileDossier.from_phase_result(
            _pr(
                output=CanonicalBundle(migration_events=(first, second)),
            ),
            replay_mode="legal_pit",
        )

        assert facade.bundle.migration_events == (second, first)

    def test_output_none_gives_empty_canonical_ops(self):
        pr = _pr()
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.bundle.structural_ops == ()

    def test_output_iterables_of_non_ops_are_rejected_by_canonical_constructor(self):
        class ResolvedOp:
            pass

        sentinel_a = ResolvedOp()
        pr = _pr(output=[sentinel_a])
        with pytest.raises(TypeError, match="CanonicalBundle or None"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_output_legal_operations_are_rejected_without_bundle(self):
        op = LegalOperation(
            op_id="legal-op-1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            source=OperationSource(
                statute_id="2010/100",
                enacted="2010-01-01",
                effective="2010-01-01",
            ),
        )
        pr = _pr(output=[op])

        with pytest.raises(TypeError, match="CanonicalBundle or None"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_output_canonical_bundle_is_accepted(self):
        op = LegalOperation(
            op_id="legal-op-2",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Updated"),
            source=OperationSource(
                statute_id="2010/101",
                enacted="2010-01-01",
                effective="2010-01-01",
            ),
        )
        temporal_event = TemporalEvent(
            event_id="bundle:1",
            kind="commence",
            scope=TemporalScope(target_statute="1991/1"),
            effective="2010-01-01",
            source=OperationSource(statute_id="2010/101", effective="2010-01-01"),
        )
        pr = _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=(temporal_event,)))

        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        assert facade.bundle.structural_ops == (op,)
        assert facade.bundle.temporal_events == (temporal_event,)

    def test_output_canonical_bundle_rejects_phase_migration_events(self):
        op = LegalOperation(
            op_id="legal-op-phase-mig",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Updated"),
            source=OperationSource(
                statute_id="2010/102",
                enacted="2010-01-01",
                effective="2010-01-01",
            ),
        )
        migration_event = MigrationEvent(
            event_id="phase:mig:1",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "2"),)),
            to_address=LegalAddress(path=(("section", "2a"),)),
            effective="2010-01-01",
            source_statute="2010/102",
        )
        pr = _pr(
            output=CanonicalBundle(structural_ops=(op,)),
            migration_events=(migration_event,),
        )

        with pytest.raises(TypeError, match="migration_events to be empty"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_output_canonical_bundle_preserves_explicit_migration_events(self):
        op = LegalOperation(
            op_id="renumber-phase",
            sequence=4,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "1"),)),
            destination=LegalAddress(path=(("section", "2"),)),
            source=OperationSource(
                statute_id="2021/204",
                enacted="2021-04-01",
                effective="2021-04-01",
            ),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),
        )
        destination = LegalAddress(path=(("section", "2"),))
        migration_event = MigrationEvent(
            event_id="phase:mig:1",
            kind="renumber",
            from_address=op.target,
            to_address=destination,
            effective="2021-04-01",
            source_statute="2021/204",
        )
        pr = _pr(output=CanonicalBundle(structural_ops=(op,), migration_events=(migration_event,)))

        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        assert len(facade.bundle.migration_events) == 1
        emitted = facade.bundle.migration_events[0]
        assert emitted.kind == "renumber"
        assert emitted.event_id == "phase:mig:1"
        assert emitted.from_address == op.target
        assert emitted.to_address == op.destination
        assert emitted.effective == "2021-04-01"
        assert emitted.source_statute == "2021/204"

    def test_output_canonical_bundle_preserves_all_fields(self):
        """CanonicalBundle passed as pr.output must be stored intact on the facade.

        This guards against data loss where only structural_ops and
        temporal_events are extracted but source_statute, target_statute,
        migration_events, effects, groups, and source are silently dropped.
        """
        op = LegalOperation(
            op_id="legal-op-full",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            source=OperationSource(
                statute_id="2020/200",
                enacted="2020-01-01",
                effective="2020-06-01",
            ),
        )
        temporal_event = TemporalEvent(
            event_id="full:1",
            kind="commence",
            scope=TemporalScope(target_statute="1990/50"),
            effective="2020-06-01",
            source=OperationSource(statute_id="2020/200", effective="2020-06-01"),
        )
        migration_event = MigrationEvent(
            event_id="mig:1",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "1"),)),
            to_address=LegalAddress(path=(("section", "1a"),)),
            effective="2020-06-01",
            source_statute="2020/200",
        )
        effect = CanonicalEffect(
            effect_id="eff:1",
            family="structural",
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            group_id="grp:1",
        )
        group = EffectGroup(
            group_id="grp:1",
            source_statute="2020/200",
        )
        op_source = OperationSource(
            statute_id="2020/200",
            enacted="2020-01-01",
            effective="2020-06-01",
        )
        bundle = CanonicalBundle(
            source_statute="2020/200",
            target_statute="1990/50",
            structural_ops=(op,),
            temporal_events=(temporal_event,),
            migration_events=(migration_event,),
            effects=(effect,),
            groups=(group,),
            source=op_source,
        )
        pr = _pr(output=bundle)
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        # Core ops and temporal events
        assert facade.bundle.structural_ops == (op,)
        assert facade.bundle.temporal_events == (temporal_event,)
        # Fields that were previously lost
        assert facade.bundle.source_statute == "2020/200"
        assert facade.bundle.target_statute == "1990/50"
        assert facade.bundle.migration_events == (migration_event,)
        assert facade.bundle.effects == (effect,)
        assert facade.bundle.groups == (group,)
        assert facade.bundle.source is op_source
        # The bundle on the facade should be the exact same object
        assert facade.bundle is bundle

    def test_findings_are_stored_without_wrapper_reprojection(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(observations=[obs], obligations=[obl])

        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        assert tuple(f.role for f in facade.finding_ledger) == ("obligation", "observation")

    def test_canonical_bundle_preserves_migration_events(self):
        migration_event = MigrationEvent(
            event_id="mig:phase-result",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "1"),)),
            to_address=LegalAddress(path=(("section", "1a"),)),
            effective="2024-01-01",
        )
        pr = PhaseResult(
            output=CanonicalBundle(migration_events=(migration_event,)),
        )

        facade = CompileDossier.from_phase_result(cast(Any, pr), replay_mode="legal_pit")

        assert facade.bundle.migration_events == (migration_event,)

    def test_absent_output_conserves_migration_events_as_unavailable(self):
        migration_event = MigrationEvent(
            event_id="mig:phase-result-absent",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "1"),)),
            to_address=LegalAddress(path=(("section", "1a"),)),
            effective="2024-01-01",
        )
        pr = PhaseResult(output=None, migration_events=(migration_event,))
        facade = CompileDossier.from_phase_result(cast(Any, pr), replay_mode="legal_pit")
        assert facade.value_availability == "unavailable"
        assert facade.bundle.migration_events == (migration_event,)
        assert facade.processing_status().kind == "blocked"

    def test_output_non_iterable_raises_type_error(self):
        # A scalar output is an invalid facade boundary shape and must fail loudly.
        pr = _pr(output=42)
        with pytest.raises(TypeError, match="CanonicalBundle or None"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_output_dict_raises_type_error(self):
        pr = _pr(output={"not": "ops"})
        with pytest.raises(TypeError, match="CanonicalBundle or None"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_compile_timelines_ex_uses_bundle_temporal_events(self):
        base = IRStatute(
            statute_id="test/facade-timeline",
            title="Facade timeline test",
            body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        )
        target = LegalAddress(path=(("section", "1"),))
        op = LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="g:facade",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2010-01-01",
                effective="2010-01-01",
            ),
        )
        event = TemporalEvent(
            event_id="commence:facade",
            group_id="g:facade",
            kind="commence",
            scope=TemporalScope(target_statute="test/facade-timeline"),
            effective="2010-01-01",
            source=OperationSource(statute_id="2010/101", effective="2010-01-01"),
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                structural_ops=(op,),
                temporal_events=(event,),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).compile_timelines_ex(base, base_date="2000-01-01")
        timelines = result.timelines
        assert result.issues == ()
        artifact = result.to_wire_artifact(producer="tests.compile_dossier", version="wire-1")
        payload = cast(Any, artifact.payload)
        assert artifact.processing_status == ProcessingStatus(kind="complete")
        assert payload["issues"] == ()

        active_2007 = select_active_version(timelines[target], "2007-01-01")
        assert active_2007 is not None
        assert active_2007.content is not None
        assert active_2007.content.text == "Base"

        active_2011 = select_active_version(timelines[target], "2011-01-01")
        assert active_2011 is not None
        assert active_2011.content is not None
        assert active_2011.content.text == "Updated"
        assert active_2011.effective == "2010-01-01"

    def test_materialize_pit_ex_uses_bundle_temporal_applicability(self):
        base = IRStatute(
            statute_id="test/facade-pit",
            title="Facade PIT test",
            body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        )
        target = LegalAddress(path=(("section", "1"),))
        op = LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Scoped"),
            group_id="g:pit",
            source=OperationSource(
                statute_id="2010/101",
                enacted="2010-01-01",
                effective="2010-01-01",
            ),
        )
        event = TemporalEvent(
            event_id="scope:pit",
            group_id="g:pit",
            kind="commence",
            effective="2010-01-01",
            source=OperationSource(statute_id="2010/101", effective="2010-01-01"),
            scope=TemporalScope(target_statute="test/facade-pit"),
)
        applicability_event = TemporalEvent(
            event_id="scope:pit:applicability",
            group_id="g:pit",
            kind="set_applicability",
            scope=TemporalScope(
                target_statute="test/facade-pit",
                predicates=(ScopePredicate(dimension="territory", includes=frozenset({"AX"})),),
),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                structural_ops=(op,),
                temporal_events=(event, applicability_event),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        degraded = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
        assert degraded.materialization_status == "degraded_missing_scope"
        assert degraded.required_dimensions == ("territory",)

        selected = CompilerService(dossier=facade).materialize_pit_ex(
            base,
            "2011-01-01",
            base_date="2000-01-01",
            territory="AX",
        )
        assert selected.materialization_status == "materialized"

    def test_materialize_pit_ex_preserves_timeline_issues_from_facade_compile(self):
        base = IRStatute(
            statute_id="test/facade-materialize-issues",
            title="Facade materialization issue preservation",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        )
        target = LegalAddress(path=(("section", "9"),))
        op = LegalOperation(
            op_id="insert-missing-payload",
            sequence=1,
            action=StructuralAction.INSERT,
            target=target,
            payload=None,
            source=OperationSource(
                statute_id="2020/9",
                enacted="2020-01-01",
                effective="2020-01-01",
            ),
            group_id="g:facade-materialize-issues",
        )
        temporal_event = TemporalEvent(
            event_id="ev:facade-materialize-issues",
            group_id="g:facade-materialize-issues",
            kind="commence",
            effective="2020-01-01",
            activation_rule=ActivationRule(kind="fixed_date", effective_date="2020-01-01"),
            scope=TemporalScope(target_statute="test/facade-materialize-issues"),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=(temporal_event,))),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).materialize_pit_ex(base, "2021-01-01", base_date="2000-01-01")

        assert result.materialization_status == "degraded_timeline_issues"
        assert any(issue.kind == "missing_insert_payload" for issue in result.issues)
        assert result.statute.body.children == ()

    def test_materialize_pit_ex_preserves_tombstones_when_compile_has_issues(self):
        """Facade issue aggregation must not sever materialization absence evidence."""
        base = IRStatute(
            statute_id="test/facade-materialize-tombstone",
            title="Facade tombstone preservation",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base text"),),
            ),
        )
        source = OperationSource(
            statute_id="2020/10",
            enacted="2020-01-01",
            effective="2020-01-01",
        )
        repeal = LegalOperation(
            op_id="repeal-section-1",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "1"),)),
            payload=None,
            source=source,
            group_id="g:facade-materialize-tombstone",
        )
        invalid_insert = LegalOperation(
            op_id="insert-missing-payload",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=None,
            source=source,
            group_id="g:facade-materialize-tombstone",
        )
        temporal_event = TemporalEvent(
            event_id="ev:facade-materialize-tombstone",
            group_id="g:facade-materialize-tombstone",
            kind="commence",
            effective="2020-01-01",
            activation_rule=ActivationRule(kind="fixed_date", effective_date="2020-01-01"),
            scope=TemporalScope(target_statute=base.statute_id),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier.from_phase_result(
            _pr(
                output=CanonicalBundle(
                    structural_ops=(repeal, invalid_insert),
                    temporal_events=(temporal_event,),
                )
            ),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).materialize_pit_ex(base, "2021-01-01", base_date="2000-01-01")

        assert any(issue.kind == "missing_insert_payload" for issue in result.issues)
        assert len(result.tombstones) == 1
        assert result.tombstones[0].address == repeal.target
        assert result.tombstones[0].source_statute == source.statute_id

    def test_materialize_pit_ex_preserves_missing_replace_payload_issue_from_facade_compile(self):
        base = IRStatute(
            statute_id="test/facade-replace-issues",
            title="Facade replace issue preservation",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base text"),),
            ),
        )
        target = LegalAddress(path=(("section", "1"),))
        op = LegalOperation(
            op_id="replace-missing-payload",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            payload=None,
            source=OperationSource(
                statute_id="2020/9",
                enacted="2020-01-01",
                effective="2020-01-01",
            ),
            group_id="g:facade-replace-issues",
        )
        temporal_event = TemporalEvent(
            event_id="ev:facade-replace-issues",
            group_id="g:facade-replace-issues",
            kind="commence",
            effective="2020-01-01",
            activation_rule=ActivationRule(kind="fixed_date", effective_date="2020-01-01"),
            scope=TemporalScope(target_statute="test/facade-replace-issues"),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=(temporal_event,))),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).materialize_pit_ex(base, "2021-01-01", base_date="2000-01-01")

        assert result.materialization_status == "degraded_timeline_issues"
        assert any(issue.kind == "missing_replace_payload" for issue in result.issues)
        assert result.statute.body.children[0].text == "Base text"
        artifact = result.to_wire_artifact(producer="tests.compile_dossier", version="wire-1")
        payload = cast(Any, artifact.payload)
        assert artifact.schema == "lawvm.materialization_result"
        assert payload["materialization_status"] == "degraded_timeline_issues"
        assert artifact.processing_status == ProcessingStatus(
            kind="partial",
            blockers=("timeline.missing_replace_payload",),
        )
        assert payload["issues"][0]["rule_id"] == "timeline.missing_replace_payload"
        assert payload["issues"][0]["strict_disposition"] == "block"
        projected = CompilerService(dossier=facade).materialize_pit_findings(base, "2021-01-01", base_date="2000-01-01")
        assert len(projected) == 1
        assert projected[0].kind == "TIME.TIMELINE_EXECUTION_ISSUE"
        assert projected[0].blocking is True
        assert projected[0].detail["rule_id"] == "timeline.missing_replace_payload"

    def test_materialize_pit_ex_preserves_unresolved_contingent_skip(self):
        base = IRStatute(
            statute_id="test/facade-contingent-skip",
            title="Facade contingent skip preservation",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base text"),),
            ),
        )
        target = LegalAddress(path=(("section", "1"),))
        op = LegalOperation(
            op_id="replace-contingent",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Contingent text"),
            source=OperationSource(
                statute_id="2020/10",
                enacted="2020-01-01",
                effective="2020-01-01",
            ),
            group_id="g:facade-contingent-skip",
        )
        temporal_event = TemporalEvent(
            event_id="ev:facade-contingent-skip",
            group_id="g:facade-contingent-skip",
            kind="commence",
            activation_rule=ActivationRule(kind="pending_decree"),
            scope=TemporalScope(target_statute="test/facade-contingent-skip"),
            source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
        )
        facade = CompileDossier.from_phase_result(
            _pr(output=CanonicalBundle(structural_ops=(op,), temporal_events=(temporal_event,))),
            replay_mode="legal_pit",
        )

        result = CompilerService(dossier=facade).materialize_pit_ex(base, "2021-01-01", base_date="2000-01-01")

        assert result.materialization_status == "degraded_timeline_issues"
        assert any(issue.kind == "skipped_contingent_unresolved" for issue in result.issues)
        assert result.statute.body.children[0].text == "Base text"
        artifact = result.to_wire_artifact(producer="tests.compile_dossier", version="wire-1")
        assert artifact.processing_status == ProcessingStatus(
            kind="partial",
            blockers=("timeline.skipped_contingent_unresolved",),
        )
        projected = CompilerService(dossier=facade).materialize_pit_findings(base, "2021-01-01", base_date="2000-01-01")
        assert len(projected) == 1
        assert projected[0].kind == "TIME.TIMELINE_EXECUTION_ISSUE"
        assert projected[0].blocking is True
        assert projected[0].detail["rule_id"] == "timeline.skipped_contingent_unresolved"

    def test_output_string_raises_type_error(self):
        pr = _pr(output="not ops")
        with pytest.raises(TypeError, match="CanonicalBundle or None"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_output_iterable_with_non_resolvedop_items_raises_type_error(self):
        pr = _pr(output=["not", "ops"])
        with pytest.raises(TypeError, match="CanonicalBundle or None"):
            CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

    def test_facade_is_frozen(self):
        pr = _pr()
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        with pytest.raises((AttributeError, TypeError)):
            cast(Any, facade).replay_mode = "other"


# ---------------------------------------------------------------------------
# has_blocking
# ---------------------------------------------------------------------------

class TestHasBlocking:
    def test_no_obligations_is_not_blocking(self):
        pr = _pr()
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is False

    def test_blocking_obligation_sets_has_blocking(self):
        obl = _obl("APPLY.STRICT_REJECTED_UNCOVERED_BODY", blocking=True)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is True

    def test_non_blocking_obligation_does_not_set_has_blocking(self):
        obl = _obl("ELAB.SPARSE_PAYLOAD_LEFTOVER", blocking=False)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is False

    def test_mixed_blocking_and_non_blocking_is_blocking(self):
        obl_a = _obl("ELAB.SPARSE_PAYLOAD_LEFTOVER", blocking=False)
        obl_b = _obl("APPLY.STRICT_REJECTED_UNCOVERED_BODY", blocking=True)
        pr = _pr(obligations=[obl_a, obl_b])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is True


# ---------------------------------------------------------------------------
# strictness
# ---------------------------------------------------------------------------

class TestStrictness:
    def test_no_blocking_obligations_does_not_set_has_blocking(self):
        pr = _pr()
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is False

    def test_blocking_obligation_sets_has_blocking(self):
        obl = _obl("APPLY.STRICT_REJECTED_UNCOVERED_BODY", blocking=True)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is True

    def test_non_blocking_obligation_does_not_set_has_blocking(self):
        obl = _obl("ELAB.SPARSE_PAYLOAD_LEFTOVER", blocking=False)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is False

    def test_has_blocking_tracks_verdict_conflicts(self):
        obl = _obl("APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH", blocking=True)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert facade.has_blocking is True

    def test_verdict_conflict_with_blocking_obligation_uses_ledger(self):
        # When verdict says strict_clean but ledger has blocking findings,
        # has_blocking() uses the ledger as ground truth (not the verdict).
        verdict = CompileVerdict(
            mode="strict",
            profile=FINLAND_INGESTION_V1.name,
            verdict_status="strict_clean",
        )
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY", blocking=True)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(
            pr,
            replay_mode="legal_pit",
            verdict=verdict,
        )
        # Ledger is ground truth: blocking obligation means strict=False
        assert facade.has_blocking is True


# ---------------------------------------------------------------------------
# quirks_used
# ---------------------------------------------------------------------------

class TestQuirksUsed:
    def test_no_observations_returns_empty(self):
        pr = _pr()
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert quirks_used_from_findings(facade.finding_ledger) == ()

    def test_quirks_obs_kind_is_returned(self):
        obl = _obl("APPLY.LEGACY_DISPATCH_FALLBACK")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        result = quirks_used_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in result) == (obl.kind,)

    def test_non_quirks_obs_kind_is_excluded(self):
        obs = _obs("PARSE.DUPLICATE_TARGET_OP")
        pr = _pr(observations=[obs])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert quirks_used_from_findings(facade.finding_ledger) == ()

    def test_mixed_observations_filters_correctly(self):
        obs_quirks = _obs("ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE")
        obs_other = _obs("LOWER.CONTEXT_DEPENDENT_ANCHOR")
        pr = _pr(observations=[obs_quirks, obs_other])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        result = quirks_used_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in result) == (obs_quirks.kind,)

    def test_all_registered_quirks_kinds_are_detected(self):
        """Smoke test that the _QUIRKS_OBS_KINDS set is reachable and non-empty."""
        assert len(_QUIRKS_OBS_KINDS) > 0
        for kind in _QUIRKS_OBS_KINDS:
            spec = get_finding_spec(kind)
            assert spec is not None
            if spec.role == "observation":
                pr = _pr(observations=[_obs(kind)])
            elif spec.role == "obligation":
                pr = _pr(obligations=[_obl(kind)])
            else:
                pr = _pr(
                    output=CanonicalBundle(),
                    violations=[
                        Violation(
                            kind=kind,
                            stage="test_stage",
                            detail={},
                        )
                    ],
                )
            facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
            assert kind in {
                finding.kind for finding in quirks_used_from_findings(facade.finding_ledger)
            }, (
                f"quirks_used() should detect kind={kind!r}"
            )


# ---------------------------------------------------------------------------
# source_completeness_issues
# ---------------------------------------------------------------------------

class TestSourceCompletenessIssues:
    def test_empty_returns_empty_tuple(self):
        pr = _pr()
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert source_completeness_issues_from_findings(facade.finding_ledger) == ()

    def test_source_pathology_obs_is_returned(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        pr = _pr(observations=[obs])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in issues) == (obs.kind,)

    def test_missing_payload_surface_obs_is_returned(self):
        obs = _obs("ELAB.MISSING_PAYLOAD_SURFACE")
        pr = _pr(observations=[obs])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in issues) == (obs.kind,)

    def test_source_corrected_by_patch_obl_is_returned(self):
        obl = _obl("APPLY.SOURCE_CORRECTED_BY_PATCH")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in issues) == (obl.kind,)

    def test_strict_rejected_source_pathology_obl_is_returned(self):
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in issues) == (obl.kind,)

    def test_apply_source_pathology_wrapped_violation_is_returned(self):
        vio = Violation(
            kind="RUNTIME.VIOLATION",
            stage="replay",
            detail={"barrier_code": "APPLY.SOURCE_PATHOLOGY_DETECTED"},
            source_statute="2024/1",
        )
        pr = _pr(violations=[vio])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in issues) == (vio.kind,)

    def test_apply_source_incomplete_obl_is_returned(self):
        obl = _obl("APPLY.SOURCE_INCOMPLETE")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert tuple(f.kind for f in issues) == (obl.kind,)

    def test_unrelated_obs_not_returned(self):
        obs = _obs("PARSE.DUPLICATE_TARGET_OP")
        pr = _pr(observations=[obs])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        assert source_completeness_issues_from_findings(facade.finding_ledger) == ()

    def test_unrelated_obl_not_returned(self):
        obl = _obl("APPLY.STRICT_REJECTED_UNCOVERED_BODY")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert obl.kind not in {finding.kind for finding in issues}

    def test_mixed_obs_and_obl_returns_both_when_relevant(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(observations=[obs], obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
        issues = source_completeness_issues_from_findings(facade.finding_ledger)
        assert {finding.kind for finding in issues} == {obs.kind, obl.kind}

    def test_all_registered_source_completeness_obs_kinds_detected(self):
        """Smoke test for _SOURCE_COMPLETENESS_OBS_KINDS coverage."""
        assert len(_SOURCE_COMPLETENESS_OBS_KINDS) > 0
        for kind in _SOURCE_COMPLETENESS_OBS_KINDS:
            obs = _obs(kind)
            pr = _pr(observations=[obs])
            facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
            issues = source_completeness_issues_from_findings(facade.finding_ledger)
            assert kind in {finding.kind for finding in issues}, (
                f"source_completeness_issues() should detect obs kind={kind!r}"
            )

    def test_all_registered_source_completeness_obl_kinds_detected(self):
        """Smoke test for _SOURCE_COMPLETENESS_OBL_KINDS coverage."""
        assert len(_SOURCE_COMPLETENESS_OBL_KINDS) > 0
        for kind in _SOURCE_COMPLETENESS_OBL_KINDS:
            spec = get_finding_spec(kind)
            assert spec is not None
            if spec.role == "barrier":
                vio = Violation(
                    kind="RUNTIME.VIOLATION",
                    stage="test_stage",
                    detail={"barrier_code": kind},
                    source_statute="2024/1",
                )
                pr = _pr(violations=[vio])
            else:
                obl = _obl(kind)
                pr = _pr(obligations=[obl])
            facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")
            issues = source_completeness_issues_from_findings(facade.finding_ledger)
            issue_codes = {
                str(finding.detail.get("barrier_code") or finding.kind)
                for finding in issues
            }
            assert kind in issue_codes, (
                f"source_completeness_issues() should detect obl kind={kind!r}"
            )


class TestFindingProjection:
    def test_findings_projects_observations_and_obligations(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(observations=[obs], obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        findings = facade.finding_ledger

        assert [finding.role for finding in findings] == ["obligation", "observation"]
        assert findings[0].kind == obl.kind
        assert findings[1].kind == obs.kind
        assert findings[0].blocking is True

    def test_strict_fail_reasons_projects_from_blocking_obligations(self):
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        assert tuple(facade.to_wire_artifact().processing_status.blockers or ()) == (
            "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
        )

    def test_strict_fail_reasons_prefers_verdict_barriers(self):
        verdict = CompileVerdict(
            mode="strict",
            profile=FINLAND_INGESTION_V1.name,
            verdict_status="strict_blocked_by_recovery",
            barrier_codes=(),
        )
        pr = _pr(obligations=[_obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")])
        facade = CompileDossier.from_phase_result(
            pr,
            replay_mode="legal_pit",
            verdict=verdict,
        )

        assert tuple(facade.to_wire_artifact().processing_status.blockers or ()) == (
            "strict_blocked_by_recovery",
        )

    def test_strict_fail_reasons_includes_violations_even_with_verdict(self):
        verdict = CompileVerdict(
            mode="strict",
            profile=FINLAND_INGESTION_V1.name,
            verdict_status="strict_blocked_by_recovery",
            barrier_codes=(),
        )
        vio = Violation(
            kind="RUNTIME.VIOLATION",
            stage="apply",
            detail={"message": "boom"},
            source_statute="2024/1",
        )
        pr = _pr(violations=[vio])
        facade = CompileDossier.from_phase_result(
            pr,
            replay_mode="legal_pit",
            verdict=verdict,
        )

        assert tuple(facade.to_wire_artifact().processing_status.blockers or ()) == (
            "RUNTIME.VIOLATION",
        )

    def test_projection_rows_projects_signal_rows(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY")
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        pr = _pr(observations=[obs], obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        rows = _projection_rows(facade)

        assert [row["kind"] for row in rows] == [
            "ELAB.SOURCE_PATHOLOGY",
            "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
        ]
        assert rows[0]["blocking"] is False
        assert rows[1]["blocking"] is True
        assert rows[0]["role"] == "observation"
        assert rows[1]["role"] == "obligation"

    def test_projection_rows_are_canonically_sorted(self):
        obs = _obs("PARSE.DUPLICATE_TARGET_OP", stage="z")
        obl = _obl("APPLY.STRICT_REJECTED_UNCOVERED_BODY", stage="a")
        pr = _pr(observations=[obs], obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        rows = _projection_rows(facade)

        assert [row["kind"] for row in rows] == [
            "PARSE.DUPLICATE_TARGET_OP",
            "APPLY.STRICT_REJECTED_UNCOVERED_BODY",
        ]
        assert [row["role"] for row in rows] == ["observation", "obligation"]

    def test_projection_rows_prefer_detail_source_statute(self):
        obs = Observation(
            kind="ELAB.SOURCE_PATHOLOGY",
            stage="elab",
            detail={"source_statute": "2020/100", "message": "detail wins"},
            source_statute="1999/1",
        )
        pr = _pr(observations=[obs])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        rows = _projection_rows(facade)

        assert rows[0]["source"] == "2020/100"
        assert rows[0]["message"] == "detail wins"


class TestOptionalDossierFields:
    def test_source_pathology_codes_project_from_findings(self):
        facade = CompileDossier.from_phase_result(
            _pr(
                output=CanonicalBundle(),
                observations=[
                    Observation(
                        kind="ELAB.SOURCE_PATHOLOGY",
                        stage="test_stage",
                        detail={
                            "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
                            "target_unit_kind": "section",
                        },
                    )
                ],
            ),
            replay_mode="legal_pit",
        )
        assert tuple(
            row["code"] for row in _source_pathology_rows(facade) if row["code"]
        ) == ("DESTRUCTIVE_SHAPE_LOSS_RISK",)

    def test_source_pathology_diagnostic_reasons_project_from_findings(self):
        facade = CompileDossier.from_phase_result(
            _pr(
                output=CanonicalBundle(),
                observations=[
                    Observation(
                        kind="ELAB.SOURCE_PATHOLOGY",
                        stage="test_stage",
                        detail={
                            "code": "PARTIAL_WHOLE_SECTION_PAYLOAD",
                            "target_unit_kind": "section",
                            "detail": {"diagnostic_reason": "live_body_dominates_amend_body"},
                        },
                    )
                ],
            ),
            replay_mode="legal_pit",
        )
        assert tuple(
            cast(dict[str, Any], row["detail"]).get("diagnostic_reason")
            for row in _source_pathology_rows(facade)
            if cast(dict[str, Any], row["detail"]).get("diagnostic_reason")
        ) == ("live_body_dominates_amend_body",)

    def test_summary_projection_contains_projected_counts_and_codes(self):
        obs = Observation(
            kind="ELAB.SOURCE_PATHOLOGY",
            stage="test_stage",
            detail={
                "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
                "target_unit_kind": "section",
                "detail": {"diagnostic_reason": "partial_body_only"},
            },
        )
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY")
        vio = Violation(
            kind="RUNTIME.VIOLATION",
            stage="apply",
            detail={"message": "boom"},
            source_statute="2024/1",
        )
        pr = _pr(observations=[obs], obligations=[obl], violations=[vio])
        facade = CompileDossier.from_phase_result(
            pr,
            replay_mode="legal_pit",
        )

        assert len(facade.finding_ledger) == 3
        assert tuple(facade.to_wire_artifact().processing_status.blockers or ()) == (
            "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
            "RUNTIME.VIOLATION",
        )
        assert tuple(row["code"] for row in _source_pathology_rows(facade) if row["code"]) == (
            "DESTRUCTIVE_SHAPE_LOSS_RISK",
        )
        assert tuple(
            cast(dict[str, Any], row["detail"])["diagnostic_reason"]
            for row in _source_pathology_rows(facade)
            if cast(dict[str, Any], row["detail"]).get("diagnostic_reason")
        ) == ("partial_body_only",)
        assert [
            row["kind"] for row in _projection_rows(facade) if row["role"] == "violation"
        ] == ["RUNTIME.VIOLATION"]


class TestWireArtifact:
    def test_wire_projection_is_sorted_and_summary_shaped(self):
        obs = _obs("ELAB.SOURCE_PATHOLOGY", stage="b")
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY", stage="a", blocking=True)
        vio = Violation(
            kind="RUNTIME.VIOLATION",
            stage="apply",
            detail={"message": "boom"},
            source_statute="2024/1",
        )
        pr = _pr(
            output=CanonicalBundle(
                migration_events=(
                    MigrationEvent(
                        event_id="migration:1",
                        kind="renumber",
                        from_address=LegalAddress(path=(("section", "1"),)),
                        to_address=LegalAddress(path=(("section", "2"),)),
                    ),
                ),
                temporal_events=(
                    TemporalEvent(
                        event_id="wire:1",
                        kind="commence",
                        scope=TemporalScope(target_statute="1991/1"),
                        activation_rule=ActivationRule(kind="fixed_date", effective_date="2024-01-01"),
                        source=OperationSource(statute_id="2024/1", title="Wire source", enacted="2024-01-01"),
                    ),
                ),
            ),
            observations=[obs],
            obligations=[obl],
            violations=[vio],
        )
        facade = CompileDossier.from_phase_result(
            pr,
            replay_mode="legal_pit",
            strict_profile_name="finland_ingestion_v1",
        )
        artifact = facade.to_wire_artifact()

        payload = cast(Any, artifact.payload)

        assert payload["replay_mode"] == "legal_pit"
        assert payload["strict_profile_name"] == "finland_ingestion_v1"
        assert "strict_pass" not in payload
        assert payload["bundle"]["structural_ops_count"] == 0
        assert payload["bundle"]["temporal_events_count"] == 1
        assert payload["bundle"]["direct_temporal_events_count"] == 1
        assert payload["bundle"]["lifecycle_projected_temporal_events_count"] == 0
        assert payload["bundle"]["temporal_event_kinds"] == ("commence",)
        assert payload["bundle"]["temporal_events_with_activation_rules"] == 1
        assert payload["bundle"]["temporal_events_with_source"] == 1
        assert payload["bundle"]["temporal_event_activation_rule_kinds"] == ("fixed_date",)
        assert payload["bundle"]["migration_events_count"] == 1
        assert payload["bundle"]["migration_event_kinds"] == ("renumber",)
        assert tuple(artifact.processing_status.blockers or ()) == (
            "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
            "RUNTIME.VIOLATION",
        )
        assert tuple(item["role"] for item in payload["findings"]) == (
            "obligation",
            "observation",
            "violation",
        )

    def test_to_wire_artifact_exposes_effect_lifecycle_graph_summary(self):
        instrument = SourceInstrumentRef(
            instrument_id="2024/1",
            title="Amending Act",
            enacted="2024-01-01",
            effective="2024-02-01",
        )
        witness = SourceProvisionRef(
            instrument=instrument,
            path=("1",),
            text_excerpt="Effect witness",
            rule_id="test.effect_graph_wire",
        )
        target_effect = EffectRef(
            effect_id="effect:2024/1:op-1",
            source_instrument=instrument,
            target_statute="1991/1",
            target_address=LegalAddress(path=(("section", "4 a"),)),
            projection_group_id="g:2024/1:op-1",
            source_provision=witness,
        )
        relation = EffectRelation(
            relation_id="relation:2024/1:op-1",
            kind="repeals_effect",
            source_provision=witness,
            target_effect=target_effect,
            detail={"source_finding": "APPLY.META_REPEAL_EFFECT_RECORDED"},
        )
        lifecycle_event = EffectLifecycleEvent(
            lifecycle_event_id="lifecycle:2024/1:op-1:repeal",
            kind="repeal_effect",
            source_provision=witness,
            effect=target_effect,
            relation=relation,
            executable=False,
            detail={"projection": "effect_relation_signal"},
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                source_effects=(target_effect,),
                effect_relations=(relation,),
                effect_lifecycle_events=(lifecycle_event,),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        artifact = facade.to_wire_artifact()
        payload = cast(Any, artifact.payload)

        assert payload["bundle"]["source_effects_count"] == 1
        assert payload["bundle"]["source_effect_ids"] == ("effect:2024/1:op-1",)
        assert payload["bundle"]["effect_relations_count"] == 1
        assert payload["bundle"]["effect_relation_ids"] == ("relation:2024/1:op-1",)
        assert payload["bundle"]["effect_relation_kinds"] == ("repeals_effect",)
        assert payload["bundle"]["effect_lifecycle_events_count"] == 1
        assert payload["bundle"]["effect_lifecycle_event_ids"] == (
            "lifecycle:2024/1:op-1:repeal",
        )
        assert payload["bundle"]["effect_lifecycle_event_kinds"] == ("repeal_effect",)
        assert payload["bundle"]["source_effects"] == [
            {
                "effect_id": "effect:2024/1:op-1",
                "source_instrument": {
                    "instrument_id": "2024/1",
                    "title": "Amending Act",
                    "enacted": "2024-01-01",
                    "effective": "2024-02-01",
                    "expires": "",
                },
                "target_statute": "1991/1",
                "target_address": {
                    "path": [{"kind": "section", "label": "4 a"}],
                },
                "projection_group_id": "g:2024/1:op-1",
                "source_provision": {
                    "instrument": {
                        "instrument_id": "2024/1",
                        "title": "Amending Act",
                        "enacted": "2024-01-01",
                        "effective": "2024-02-01",
                        "expires": "",
                    },
                    "path": ["1"],
                    "span_id": "",
                    "text_excerpt": "Effect witness",
                    "rule_id": "test.effect_graph_wire",
                    "witness_id": "2024/1:1",
                },
            },
        ]
        assert payload["bundle"]["effect_relations"] == [
            {
                "relation_id": "relation:2024/1:op-1",
                "kind": "repeals_effect",
                "source_provision": payload["bundle"]["source_effects"][0]["source_provision"],
                "target_effect_id": "effect:2024/1:op-1",
                "target_instrument": None,
                "source_effect_id": "",
                "target_resolution": {
                    "kind": "target_effect_resolved",
                    "matched_effect_count": 1,
                    "non_executable_reason": "",
                },
                "detail": {"source_finding": "APPLY.META_REPEAL_EFFECT_RECORDED"},
            },
        ]
        assert payload["bundle"]["effect_lifecycle_events"] == [
            {
                "lifecycle_event_id": "lifecycle:2024/1:op-1:repeal",
                "kind": "repeal_effect",
                "source_provision": payload["bundle"]["source_effects"][0]["source_provision"],
                "effect_id": "effect:2024/1:op-1",
                "relation_id": "relation:2024/1:op-1",
                "effective": "",
                "expires": "",
                "expiry_convention": "exclusive_cutoff",
                "temporal_event": None,
                "executable": False,
                "intended_lifecycle_kind": "",
                "intended_relation_kind": "",
                "detail": {"projection": "effect_relation_signal"},
            },
        ]

    def test_to_wire_artifact_counts_lifecycle_projected_temporal_events_as_executable(self):
        instrument = SourceInstrumentRef(instrument_id="2024/1")
        witness = SourceProvisionRef(instrument=instrument, path=("1",))
        effect = EffectRef(
            effect_id="effect:2024/1:op-1",
            source_instrument=instrument,
            target_statute="1991/1",
            target_address=LegalAddress(path=(("section", "1"),)),
            source_provision=witness,
        )
        lifecycle_event = EffectLifecycleEvent(
            lifecycle_event_id="lifecycle:2024/1:op-1:commence",
            kind="commence_effect",
            source_provision=witness,
            effect=effect,
            effective="2024-01-01",
        )
        facade = CompileDossier(
            bundle=CanonicalBundle(
                source_effects=(effect,),
                effect_lifecycle_events=(lifecycle_event,),
            ),
            finding_ledger=(),
            replay_mode="legal_pit",
        )

        artifact = facade.to_wire_artifact()
        payload = cast(Any, artifact.payload)

        assert payload["bundle"]["temporal_events_count"] == 1
        assert payload["bundle"]["direct_temporal_events_count"] == 0
        assert payload["bundle"]["lifecycle_projected_temporal_events_count"] == 1
        assert payload["bundle"]["temporal_event_kinds"] == ("commence",)

    def test_to_wire_artifact_wraps_projection_with_versioned_status(self):
        obl = _obl("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY", blocking=True)
        pr = _pr(obligations=[obl])
        facade = CompileDossier.from_phase_result(pr, replay_mode="legal_pit")

        artifact = facade.to_wire_artifact(
            producer="tests.compile_dossier",
            version="wire-1",
        )

        assert isinstance(artifact, TransportEnvelope)
        assert artifact.schema == "lawvm.compile_dossier"
        assert artifact.producer == "tests.compile_dossier"
        assert artifact.version == "wire-1"
        assert artifact.processing_status == ProcessingStatus(
            kind="partial",
            blockers=("ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",),
        )
        payload = cast(Any, artifact.payload)

    def test_wire_projection_rejects_non_jsonable_detail_values(self):
        obs = Observation(
            kind="ELAB.SOURCE_PATHOLOGY",
            stage="test_stage",
            detail={"bad": {1, 2}},
        )
        with pytest.raises(ValueError, match="wire-encodable"):
            CompileDossier.from_phase_result(
                _pr(observations=[obs]),
                replay_mode="legal_pit",
            )


class TestFacadeSummaryPrinting:
    def test_print_facade_summary_includes_source_pathology_reasons(self, capsys):
        try:
            from lawvm.tools.explain import _print_facade_summary
        except ImportError as exc:
            pytest.skip(f"stale explain imports outside compile_facade lane: {exc}")

        facade = CompileDossier.from_phase_result(
            _pr(
                output=CanonicalBundle(),
                observations=[
                    Observation(
                        kind="ELAB.SOURCE_PATHOLOGY",
                        stage="test_stage",
                        detail={
                            "code": "PARTIAL_WHOLE_SECTION_PAYLOAD",
                            "target_unit_kind": "section",
                            "detail": {"diagnostic_reason": "live_body_dominates_amend_body"},
                        },
                    )
                ],
            ),
            replay_mode="legal_pit",
        )

        _print_facade_summary(facade)

        out = capsys.readouterr().out
        assert "Pathologies  : PARTIAL_WHOLE_SECTION_PAYLOAD" in out
        assert "Pathology reasons : live_body_dominates_amend_body" in out

    def test_print_facade_summary_accepts_explicit_html_noncomm_reason(self, capsys):
        try:
            from lawvm.tools.explain import _print_facade_summary
        except ImportError as exc:
            pytest.skip(f"stale explain imports outside compile_facade lane: {exc}")

        facade = CompileDossier.from_phase_result(
            _pr(),
            replay_mode="official_consolidation",
        )

        _print_facade_summary(
            facade,
            html_noncommensurable_reason="oracle_extra_scoped_labels:chapter:15/section:1",
        )

        out = capsys.readouterr().out
        assert "HTML/XML reason : oracle_extra_scoped_labels:chapter:15/section:1" in out


def test_canonical_effect_rejects_family_action_mismatch() -> None:
    with pytest.raises(TypeError, match="family='text' requires action='text_patch'"):
        CanonicalEffect(
            effect_id="eff:mismatch",
            family="text",
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        )
