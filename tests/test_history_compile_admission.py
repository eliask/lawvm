"""Public-entry history admission and composition-path regressions."""

from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import admit_history_compile_input, compile_timelines, compile_timelines_ex
from lawvm.core.timeline_output_verification import (
    TimelineOrdinaryHistoryOutputBindingAgreement,
)
from lawvm.core.timeline_results import (
    NoContributionHistory,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCompilationResult,
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionDisagreement,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
    TimelineOrdinaryHistoryOriginalCustody,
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
            checked_transition_history_input=cast(TimelineCheckedTransitionHistoryInputAccount | None, sentinel),
            checked_history_composition=cast(TimelineCheckedHistoryComposition | None, sentinel),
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
            checked_history_composition=cast(TimelineCheckedHistoryComposition | None, sentinel),
            checked_history_composition_expected_population=cast(TimelineCheckedHistoryCompositionExpectedPopulation | None, sentinel),
            ordinary_history_composition=cast(TimelineOrdinaryHistoryComposition | None, sentinel),
            ordinary_history_composition_expected_population=cast(TimelineOrdinaryHistoryCompositionExpectedPopulation | None, sentinel),
        )
    assert str(caught.value) == "checked-history composition must be exact"


def test_direct_entry_singular_and_ordinary_stays_on_the_ordinary_type_error() -> None:
    sentinel = _CompositionSentinel()
    with pytest.raises(TypeError) as caught:
        compile_timelines(
            _statute(),
            [],
            checked_transition_history_input=cast(TimelineCheckedTransitionHistoryInputAccount | None, sentinel),
            ordinary_history_composition=cast(TimelineOrdinaryHistoryComposition | None, sentinel),
            ordinary_history_composition_expected_population=cast(TimelineOrdinaryHistoryCompositionExpectedPopulation | None, sentinel),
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
            checked_transition_history_input=cast(TimelineCheckedTransitionHistoryInputAccount | None, sentinel),
            checked_history_composition=cast(TimelineCheckedHistoryComposition | None, sentinel),
        )
    assert str(caught.value) == (
        "compile_timelines_ex cannot combine a singular checked-history input with a checked-history composition"
    )


def test_compile_timelines_ex_preserves_custody_without_composition_refusal() -> None:
    with pytest.raises(ValueError) as caught:
        compile_timelines_ex(
            _statute(),
            [],
            ordinary_history_original_custody=cast(TimelineOrdinaryHistoryOriginalCustody | None, object()),
        )
    assert str(caught.value) == ("ordinary-history original custody requires its typed composition")


def test_compile_timelines_ex_preserves_expected_population_without_composition() -> None:
    with pytest.raises(ValueError) as caught:
        compile_timelines_ex(
            _statute(),
            [],
            checked_history_composition_expected_population=cast(TimelineCheckedHistoryCompositionExpectedPopulation | None, object()),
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
    assert result.absence_admission_context is not None
    with pytest.raises(TypeError, match="complete admitted history evidence"):
        VerifiedTimelineCompilation(
            finish_bundle=result.finish_bundle,
            output_verification=result.output_verification_agreement,
            history_binding=ordinary_binding,
            execution_account=result.version_index_account.execution_account,
            required_effect_influence_account=empty_influence,
            history_input=NoContributionHistory(),
            absence_admission_context=result.absence_admission_context,
        )


def test_mutating_writer_consumes_admitted_history_without_legacy_keywords(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A checked contribution reaches the actual writer through one mode."""
    import inspect
    from collections.abc import Callable

    import lawvm.core.timeline as timeline_module
    from lawvm.core.timeline_results import TimelineCheckedTransitionHistoryInputAccount
    from tests.test_timeline_history_input_account import _AFFECTED, _positive_account

    real_writer = timeline_module._write_admitted_timelines
    parameters = inspect.signature(real_writer).parameters
    assert "history_input" in parameters
    assert not any(
        name in parameters
        for name in (
            "checked_transition_history_input",
            "checked_history_composition",
            "checked_history_composition_expected_population",
            "ordinary_history_composition",
            "ordinary_history_composition_expected_population",
            "ordinary_history_original_custody",
        )
    )
    account = _positive_account()
    observed_modes: list[object] = []
    def observe[**P, R](function: Callable[P, R]) -> Callable[P, R]:
        def writer(*args: P.args, **kwargs: P.kwargs) -> R:
            observed_modes.append(kwargs["history_input"])
            return function(*args, **kwargs)

        return writer

    monkeypatch.setattr(timeline_module, "_write_admitted_timelines", observe(real_writer))
    compiled = compile_timelines_ex(
        IRStatute(statute_id=_AFFECTED, title="Checked mode", body=IRNode(kind=IRNodeKind.BODY)),
        [],
        checked_transition_history_input=account,
    )
    assert observed_modes == [account]
    assert type(observed_modes[0]) is TimelineCheckedTransitionHistoryInputAccount
    assert compiled.complete_history_input_account is not None
    assert compiled.complete_history_input_account.contribution_count == 1
    assert compiled.required_effect_influence_account is account.influence_account


def test_direct_entry_preserves_ordinary_singular_mixture_refusals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid ordinary input cannot hide a supplied singular account.

    The parent setup is synthetic and bypasses its unrelated transparent-family
    setup guard. The asserted relation is the real Core compatibility entry.
    """
    import inspect

    import lawvm.core.timeline as timeline_module
    from lawvm.substrate.canonical_json import canonical_json_bytes
    from tests.test_fi_outside_ordinary_composition import _honest_ordinary_run
    from tests.test_timeline_history_input_account import (
        _account,
        _benign,
        _positive_account,
        _unresolved,
    )

    with monkeypatch.context() as setup:
        setup.setattr(
            "lawvm.finland.replay_product_assembly.refuse_protected_transparent_family_assembly",
            lambda evaluation: None,
        )
        _run, kwargs, args, separate = _honest_ordinary_run(setup)
    direct_parameters = inspect.signature(compile_timelines).parameters
    direct_kwargs = {key: value for key, value in kwargs.items() if key in direct_parameters}
    custody = timeline_module.timeline_ordinary_history_original_custody_from_receiving(separate)
    projection = timeline_module.timeline_ordinary_history_composition_output_projection(
        direct_kwargs["ordinary_history_composition"],
        expected_population=direct_kwargs["ordinary_history_composition_expected_population"],
        original_custody=custody,
    )
    direct_kwargs.update(
        ordinary_history_composition_projection=projection,
        ordinary_history_composition_expectation=canonical_json_bytes(projection),
        ordinary_history_original_custody=custody,
    )
    assert len(compile_timelines(*args, **direct_kwargs)) == 7

    def forbidden_writer(**_kwargs: object) -> None:
        pytest.fail("a refused compatibility mixture reached the timeline writer")

    monkeypatch.setattr(timeline_module, "_write_admitted_timelines", forbidden_writer)
    for singular, expected_error in (
        (_positive_account(), "zero-only checked-history input refuses committed terminals"),
        (_account((), ()), "ordinary-history composition refuses retained wave accounts"),
        (_account((_benign(),), ()), "ordinary-history composition refuses retained wave accounts"),
        (_account((_unresolved(),), ()), "ordinary-history composition refuses retained wave accounts"),
    ):
        direct_kwargs["checked_transition_history_input"] = singular
        with pytest.raises(ValueError) as caught:
            compile_timelines(*args, **direct_kwargs)
        assert str(caught.value) == expected_error

    extended_parameters = inspect.signature(compile_timelines_ex).parameters
    extended_kwargs = {key: value for key, value in direct_kwargs.items() if key in extended_parameters}
    with pytest.raises(ValueError, match="cannot combine a singular checked-history input with an ordinary-history composition"):
        compile_timelines_ex(*args, **extended_kwargs)


def test_checked_legacy_result_uses_actual_equal_writer_complete_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount
    from tests.test_timeline_history_input_account import _AFFECTED, _positive_account
    from collections.abc import Callable
    from typing import Concatenate

    complete_type = TimelineCompleteHistoryInputAccount
    original_builder = complete_type.from_legacy_with_checked_contribution_population
    constructed: list[TimelineCompleteHistoryInputAccount] = []

    def observe[**P, R](
        builder: Callable[P, R], sink: list[R]
    ) -> Callable[Concatenate[type[TimelineCompleteHistoryInputAccount], P], R]:
        def counting(
            cls: type[TimelineCompleteHistoryInputAccount], *args: P.args, **kwargs: P.kwargs
        ) -> R:
            del cls
            account = builder(*args, **kwargs)
            sink.append(account)
            return account

        return counting

    counting = observe(original_builder, constructed)

    monkeypatch.setattr(complete_type, "from_legacy_with_checked_contribution_population", classmethod(counting))
    checked = _positive_account()
    result = compile_timelines_ex(
        IRStatute(statute_id=_AFFECTED, title="Checked complete owner", body=IRNode(kind=IRNodeKind.BODY)),
        [],
        checked_transition_history_input=checked,
    )
    assert len(constructed) == 2
    first, actual = constructed
    assert first is not actual and first == actual
    assert result.complete_history_input_account is actual
    assert result.version_index_account is not None
    assert result.version_index_account.execution_account.complete_history_input_account is actual
    assert result.verified_compilation is not None
    assert result.verified_compilation.complete_history_input_account is actual
    assert result.input_account is actual.legacy_input_account
    assert actual.contribution_occurrence_roots == checked.contribution_occurrence_roots
