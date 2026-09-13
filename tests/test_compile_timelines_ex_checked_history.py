"""Private compile/PIT custody: Core-neutral account into compile and PIT-1.

PRIMARY BOUNDARY. Default compile stays empty. A CORE-1-agreed checked
history input declares contribution producers, lands through accepted W1,
and carries required-effect influence for PIT-1. Active influence degrades
PIT without changing selected history. Wrappers that own compile and PIT
preserve that account through ``materialize_compiled_pit_ex``. Not serving,
not maintained-route activation.
"""

import pytest

from lawvm.core.compile_facade import CompileDossier, CompilerService
from lawvm.core.compile_result import CanonicalBundle
from lawvm.core.ir import IRNode, IRNodeKind, IRStatute
from lawvm.core.timeline import (
    compile_timelines_ex,
    materialize_compiled_pit_ex,
    materialize_pit_ex,
)
from lawvm.core.timeline_output_verification import TimelineOutputVerificationAgreement
from lawvm.core.timeline_results import (
    TimelineCompilationResult,
    TimelineCompleteHistoryInputAccount,
)
from tests.test_timeline_history_input_account import (
    _AFFECTED,
    _account,
    _positive_account,
    _tampered,
    _unresolved,
    _zero_output_account,
)


def _statute(*, statute_id: str = "test/compile-checked-history") -> IRStatute:
    return IRStatute(
        statute_id=statute_id,
        title="Checked history compile",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _complete_history(
    result: TimelineCompilationResult,
) -> TimelineCompleteHistoryInputAccount:
    history = result.complete_history_input_account
    assert history is not None
    return history


def test_default_compile_still_uses_empty_contribution_policy() -> None:
    result = compile_timelines_ex(_statute(), [])
    history = _complete_history(result)
    input_account = result.input_account
    assert input_account is not None
    assert (
        history.contribution_policy.policy_id
        == TimelineCompleteHistoryInputAccount.from_legacy(
            input_account,
            ordered_temporal_event_root=history.ordered_temporal_event_root,
        ).contribution_policy.policy_id
    )
    assert history.contribution_count == 0
    assert result.required_effect_influence_account is None
    assert type(result.output_verification_agreement) is TimelineOutputVerificationAgreement


def test_core1_disagreement_refuses_before_contribution_producers() -> None:
    with pytest.raises(TypeError, match="exact TimelineCheckedTransitionHistoryInputAccount"):
        compile_timelines_ex(
            _statute(),
            [],
            checked_transition_history_input=object(),  # ty: ignore[invalid-argument-type]
        )
    account = _tampered(_positive_account(), "committed_version_terminal_count", 99)
    with pytest.raises(ValueError, match="CORE-1 agreement before contribution producers"):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            checked_transition_history_input=account,
        )


def test_core1_account_lands_through_accepted_w1() -> None:
    account = _positive_account()
    result = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    history = _complete_history(result)
    assert history.contribution_count == 1
    assert history.contribution_occurrence_roots == account.contribution_occurrence_roots
    assert type(result.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert result.required_effect_influence_account is account.influence_account


def test_default_pit_without_influence_stays_materialized() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    pit = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(),
        version_index_account=compiled.version_index_account,
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_empty_influence_pit1_stays_materialized() -> None:
    account = _positive_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count == 0
    pit = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
        version_index_account=compiled.version_index_account,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_active_influence_degrades_pit_without_changing_history() -> None:
    account = _zero_output_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count > 0
    clean = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
        version_index_account=compiled.version_index_account,
    )
    degraded = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
        version_index_account=compiled.version_index_account,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    assert clean.materialization_status == "materialized"
    assert degraded.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in degraded.issues)
    assert clean.statute.body == degraded.statute.body


def test_influence_work_mismatch_refuses() -> None:
    account = _positive_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    with pytest.raises(ValueError, match="different affected works"):
        materialize_pit_ex(
            compiled.timelines,
            "2026-01-26",
            base=_statute(statute_id="2000/1"),
            version_index_account=compiled.version_index_account,
            required_effect_influence_account=compiled.required_effect_influence_account,
        )


def test_mismatched_work_compile_refuses_before_landing() -> None:
    with pytest.raises(ValueError, match="different affected works"):
        compile_timelines_ex(
            _statute(),
            [],
            checked_transition_history_input=_positive_account(),
        )


def test_influence_only_account_reaches_pit1_without_committed_landing() -> None:
    account = _account((_unresolved(),), ())
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    history = _complete_history(compiled)
    influence = compiled.required_effect_influence_account
    assert history.contribution_count == 0
    assert influence is account.influence_account
    assert influence is not None
    assert influence.influence_count > 0
    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
    )
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)


def test_compiled_pit_join_refuses_mismatched_base() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    with pytest.raises(ValueError, match="different works"):
        materialize_compiled_pit_ex(
            compiled,
            "2026-01-26",
            base=_statute(statute_id=_AFFECTED),
        )


def test_compiled_pit_join_refuses_non_result() -> None:
    with pytest.raises(TypeError, match="exact TimelineCompilationResult"):
        materialize_compiled_pit_ex(
            object(),  # ty: ignore[invalid-argument-type]
            "2026-01-26",
            base=_statute(),
        )


def test_compiled_pit_join_preserves_default_empty_influence() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=_statute(),
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_compiled_pit_join_classifies_active_influence() -> None:
    account = _zero_output_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
    )
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)


def test_compiler_service_default_pit_stays_materialized() -> None:
    service = CompilerService(
        dossier=CompileDossier(
            bundle=CanonicalBundle(),
            finding_ledger=(),
            replay_mode="official_consolidation",
        )
    )
    pit = service.materialize_pit_ex(_statute(), "2026-01-26")
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_compiler_service_preserves_compile_produced_influence() -> None:
    account = _zero_output_account()
    service = CompilerService(
        dossier=CompileDossier(
            bundle=CanonicalBundle(),
            finding_ledger=(),
            replay_mode="official_consolidation",
        )
    )
    pit = service.materialize_pit_ex(
        _statute(statute_id=_AFFECTED),
        "2026-01-26",
        checked_transition_history_input=account,
    )
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)
