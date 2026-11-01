"""EE/EU/UK/diagnose/CanonicalBundle preserve-or-refuse for checked history.

PRIMARY BOUNDARY. Named later-graph consumers keep empty-compile defaults.
An explicit CORE-1 account is forwarded into compile/remat or refused.
Not serving, not default-route activation, not a public CLI/HTTP field.
"""

import pytest

from lawvm.core.compile_result import CanonicalBundle
from lawvm.core.ir import IRNode, IRNodeKind, IRStatute
from lawvm.core.timeline import compile_timelines_ex
from lawvm.core.timeline_results import MaterializationUnavailableError
from lawvm.estonia.replay import compile_and_materialize_ee_checked_history
from lawvm.eu.pipeline import EUReplayPipeline, _compile_eu_timelines
from lawvm.tools import diagnose_phase
from lawvm.tools.uk_replay import compile_uk_ops_first_timelines, materialize_uk_ops_first_pit
from tests.test_timeline_history_input_account import _AFFECTED, _account, _unresolved


def _statute(*, statute_id: str = _AFFECTED) -> IRStatute:
    return IRStatute(
        statute_id=statute_id,
        title="Later-graph checked history",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _influence_account():
    return _account((_unresolved(),), ())


def test_canonical_bundle_pit_ex_absent_account_stays_materialized() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    pit = CanonicalBundle().materialize_pit_ex(
        dict(compiled.timelines),
        "2026-01-26",
        base=_statute(),
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_canonical_bundle_pit_ex_forwards_influence() -> None:
    account = _influence_account()
    compiled = compile_timelines_ex(
        _statute(),
        [],
        checked_transition_history_input=account,
    )
    base = _statute()
    clean = CanonicalBundle().materialize_pit_ex(
        dict(compiled.timelines),
        "2026-01-26",
        base=base,
    )
    degraded = CanonicalBundle().materialize_pit_ex(
        dict(compiled.timelines),
        "2026-01-26",
        base=base,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    assert clean.materialization_status == "materialized"
    assert degraded.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in degraded.issues)
    assert clean.statute.body == degraded.statute.body


def test_canonical_bundle_pit_ex_refuses_unsupported_account() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    with pytest.raises(TypeError, match="TimelineRequiredEffectInfluenceAccount"):
        CanonicalBundle().materialize_pit_ex(
            dict(compiled.timelines),
            "2026-01-26",
            base=_statute(),
            required_effect_influence_account=object(),  # ty: ignore[invalid-argument-type]
        )


def test_eu_compile_absent_account_has_no_influence() -> None:
    compiled = _compile_eu_timelines(_statute(), [], temporal_events=())
    assert compiled.required_effect_influence_account is None


def test_eu_compile_forwards_explicit_account() -> None:
    account = _influence_account()
    compiled = _compile_eu_timelines(
        _statute(),
        [],
        temporal_events=(),
        checked_transition_history_input=account,
    )
    assert compiled.required_effect_influence_account is account.influence_account
    assert compiled.required_effect_influence_account.influence_count > 0


def test_eu_replay_refuses_degraded_influence_statute(monkeypatch, tmp_path) -> None:
    """A degraded influence PIT is not returned as a successful replayed statute."""

    baseline = _statute()
    (tmp_path / "32000R0000_baseline.xhtml").write_text("<dummy/>")

    def fake_compile_ops(_self, celex: str):
        assert celex == "32000R0000"
        return []

    monkeypatch.setattr(EUReplayPipeline, "compile_ops_for_statute", fake_compile_ops)
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir",
        lambda _path, celex: baseline,
    )
    pipeline = EUReplayPipeline(cache_dir=tmp_path)
    clean = pipeline.replay_statute("32000R0000", cutoff_date="2026-01-26")
    assert clean.error is None
    assert clean.replayed is not None
    assert clean.replayed.statute_id == baseline.statute_id

    with pytest.raises(MaterializationUnavailableError) as raised:
        pipeline.replay_statute(
            "32000R0000",
            cutoff_date="2026-01-26",
            checked_transition_history_input=_influence_account(),
        )
    assert raised.value.consumer == "eu.replay_statute"
    assert raised.value.as_of == "2026-01-26"
    assert raised.value.statute_id == baseline.statute_id
    assert raised.value.materialization_status == "degraded_timeline_issues"


def test_eu_compile_refuses_unsupported_account() -> None:
    with pytest.raises(TypeError, match="TimelineCheckedTransitionHistoryInputAccount"):
        _compile_eu_timelines(
            _statute(),
            [],
            temporal_events=(),
            checked_transition_history_input=object(),  # ty: ignore[invalid-argument-type]
        )


def test_ee_helper_absent_account_stays_materialized() -> None:
    compiled, pit = compile_and_materialize_ee_checked_history(
        _statute(),
        [],
        as_of="2026-01-26",
    )
    assert compiled.required_effect_influence_account is None
    assert pit.materialization_status == "materialized"


def test_ee_helper_forwards_explicit_account() -> None:
    account = _influence_account()
    compiled, pit = compile_and_materialize_ee_checked_history(
        _statute(),
        [],
        as_of="2026-01-26",
        checked_transition_history_input=account,
    )
    assert compiled.required_effect_influence_account is account.influence_account
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)


def test_ee_helper_refuses_unsupported_account() -> None:
    with pytest.raises(TypeError, match="TimelineCheckedTransitionHistoryInputAccount"):
        compile_and_materialize_ee_checked_history(
            _statute(),
            [],
            as_of="2026-01-26",
            checked_transition_history_input=object(),  # ty: ignore[invalid-argument-type]
        )


def test_uk_ops_first_absent_account_stays_materialized() -> None:
    compiled = compile_uk_ops_first_timelines(
        _statute(),
        [],
        enacted_date="2023-01-01",
    )
    pit = materialize_uk_ops_first_pit(compiled, "2026-01-26", _statute())
    assert compiled.required_effect_influence_account is None
    assert pit.metadata.get("materialization_status", "materialized") != "degraded_timeline_issues"


def test_uk_ops_first_forwards_explicit_account() -> None:
    account = _influence_account()
    compiled = compile_uk_ops_first_timelines(
        _statute(),
        [],
        enacted_date="2023-01-01",
        checked_transition_history_input=account,
    )
    with pytest.raises(MaterializationUnavailableError) as raised:
        materialize_uk_ops_first_pit(compiled, "2026-01-26", _statute())
    assert compiled.required_effect_influence_account is account.influence_account
    assert raised.value.materialization_status == "degraded_timeline_issues"


def test_uk_ops_first_refuses_unsupported_account() -> None:
    with pytest.raises(TypeError, match="TimelineCheckedTransitionHistoryInputAccount"):
        compile_uk_ops_first_timelines(
            _statute(),
            [],
            enacted_date="2023-01-01",
            checked_transition_history_input=object(),  # ty: ignore[invalid-argument-type]
        )


def test_diagnose_absent_account_stays_complete() -> None:
    explanation = diagnose_phase._timeline_diagnostic_explanation(
        base=_statute(),
        legal_operations=[],
        temporal_events=[],
        migration_events=[],
    )
    assert explanation.capture_status == "available"
    assert explanation.materialization_status == "materialized"
    assert explanation.diagnostic_status == "complete"


def test_diagnose_forwards_explicit_account() -> None:
    account = _influence_account()
    explanation = diagnose_phase._timeline_diagnostic_explanation(
        base=_statute(),
        legal_operations=[],
        temporal_events=[],
        migration_events=[],
        checked_transition_history_input=account,
    )
    assert explanation.capture_status == "available"
    assert explanation.materialization_status == "degraded_timeline_issues"
    assert "timeline.required_effect_influence_active" in explanation.materialization_issue_rule_ids


def test_diagnose_refuses_unsupported_account() -> None:
    explanation = diagnose_phase._timeline_diagnostic_explanation(
        base=_statute(),
        legal_operations=[],
        temporal_events=[],
        migration_events=[],
        checked_transition_history_input=object(),
    )
    assert explanation.capture_status == "unavailable"
    assert explanation.capture_code == "TIMELINE_DIAGNOSTIC_CHECKED_HISTORY_TYPE_INVALID"
