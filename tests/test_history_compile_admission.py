"""Public-entry history admission and composition-path regressions."""

from dataclasses import replace

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import admit_history_compile_input, compile_timelines, compile_timelines_ex
from lawvm.core.timeline_output_verification import (
    TimelineOrdinaryHistoryOutputBindingAgreement,
)
from lawvm.core.timeline_results import (
    NoContributionHistory,
    TimelineCompilationResult,
    TimelineOrdinaryHistoryCompositionDisagreement,
    TimelineRequiredEffectInfluenceAccount,
    VerifiedTimelineCompilation,
    check_timeline_ordinary_history_composition,
)
from tests.test_timeline_ordinary_history_composition import _build_two_source_fixture


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="test/history-admission",
        title="History admission",
        body=IRNode(kind=IRNodeKind.BODY),
    )


class _CompositionSentinel:
    """Combination checks run before composition type checks.

    The parent-subject guard reads ``parent_receiving_input`` and returns
    when that attribute is absent, so the public entry reaches admission.
    """

    parent_receiving_input = None


def test_compile_timelines_preserves_singular_composition_refusal() -> None:
    sentinel = _CompositionSentinel()
    with pytest.raises(ValueError) as caught:
        compile_timelines(
            _statute(),
            [],
            checked_transition_history_input=sentinel,  # type: ignore[arg-type]
            checked_history_composition=sentinel,  # type: ignore[arg-type]
        )
    assert str(caught.value) == (
        "compile_timelines cannot combine a singular checked-history input with a checked-history composition"
    )


def test_direct_entry_checked_and_ordinary_stays_on_the_checked_type_error() -> None:
    sentinel = _CompositionSentinel()
    with pytest.raises(TypeError) as caught:
        compile_timelines(
            _statute(),
            [],
            checked_history_composition=sentinel,  # type: ignore[arg-type]
            checked_history_composition_expected_population=sentinel,  # type: ignore[arg-type]
            ordinary_history_composition=sentinel,  # type: ignore[arg-type]
            ordinary_history_composition_expected_population=sentinel,  # type: ignore[arg-type]
        )
    assert str(caught.value) == "checked-history composition must be exact"


def test_direct_entry_singular_and_ordinary_stays_on_the_ordinary_type_error() -> None:
    sentinel = _CompositionSentinel()
    with pytest.raises(TypeError) as caught:
        compile_timelines(
            _statute(),
            [],
            checked_transition_history_input=sentinel,  # type: ignore[arg-type]
            ordinary_history_composition=sentinel,  # type: ignore[arg-type]
            ordinary_history_composition_expected_population=sentinel,  # type: ignore[arg-type]
        )
    assert str(caught.value) == "ordinary-history composition must be exact"


def test_compile_timelines_preserves_projection_without_composition_refusal() -> None:
    with pytest.raises(ValueError) as caught:
        compile_timelines(
            _statute(),
            [],
            checked_history_composition_projection={},
        )
    assert str(caught.value) == ("checked-history composition projection requires its typed composition")


def test_compile_timelines_ex_preserves_singular_composition_refusal() -> None:
    sentinel = _CompositionSentinel()
    with pytest.raises(ValueError) as caught:
        compile_timelines_ex(
            _statute(),
            [],
            checked_transition_history_input=sentinel,  # type: ignore[arg-type]
            checked_history_composition=sentinel,  # type: ignore[arg-type]
        )
    assert str(caught.value) == (
        "compile_timelines_ex cannot combine a singular checked-history input with a checked-history composition"
    )


def test_compile_timelines_ex_preserves_custody_without_composition_refusal() -> None:
    with pytest.raises(ValueError) as caught:
        compile_timelines_ex(
            _statute(),
            [],
            ordinary_history_original_custody=object(),  # type: ignore[arg-type]
        )
    assert str(caught.value) == ("ordinary-history original custody requires its typed composition")


def test_compile_timelines_ex_preserves_expected_population_without_composition() -> None:
    with pytest.raises(ValueError) as caught:
        compile_timelines_ex(
            _statute(),
            [],
            checked_history_composition_expected_population=object(),  # type: ignore[arg-type]
        )
    assert str(caught.value) == ("checked_history_composition_expected_population requires a composition")


def test_empty_keywords_admit_no_contribution_history() -> None:
    admitted = admit_history_compile_input(entry="compile_timelines")
    assert type(admitted) is NoContributionHistory
    admitted_ex = admit_history_compile_input(entry="compile_timelines_ex")
    assert type(admitted_ex) is NoContributionHistory


def test_ordinary_population_mismatch_keeps_expected_population_path() -> None:
    composition, expected = _build_two_source_fixture()
    bad_expected = replace(expected, base_revision=expected.base_revision + 1)
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=bad_expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionDisagreement
    assert result.path == "expected_population"


def test_no_contribution_compile_returns_timeline_compilation_result() -> None:
    result = compile_timelines_ex(_statute(), [])
    assert type(result) is TimelineCompilationResult
    assert result.required_effect_influence_account is None
    assert result.verified_compilation is None
    assert result.input_account is not None
    assert result.complete_history_input_account is not None
    assert result.finish_bundle is not None
    assert result.output_verification_agreement is not None
    assert result.version_index_account is not None
    empty_influence = TimelineRequiredEffectInfluenceAccount(
        affected_work_id=result.input_account.base_statute_id,
        influences=(),
    )
    output_root = result.output_verification_agreement.output_account_root
    ordinary_binding = TimelineOrdinaryHistoryOutputBindingAgreement(
        expected_history_composition_root=output_root,
        output_account_root=output_root,
    )
    verified = VerifiedTimelineCompilation(
        input_account=result.input_account,
        complete_history_input_account=result.complete_history_input_account,
        finish_bundle=result.finish_bundle,
        output_verification=result.output_verification_agreement,
        history_binding=ordinary_binding,
        version_index=result.version_index_account,
        required_effect_influence_account=empty_influence,
    )
    assert type(verified.history_binding) is TimelineOrdinaryHistoryOutputBindingAgreement
    assert verified.timelines is result.finish_bundle.timelines
    assert verified.frozen_output_product is result.finish_bundle.frozen_product
