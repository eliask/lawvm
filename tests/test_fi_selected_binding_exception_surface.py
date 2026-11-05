"""Selected-binding completer exception-surface contract.

The completers close the still-open attempt for total seed->terminal
accounting, then propagate: typed route-admission refusals, programming
errors (TypeError/IndexError/AttributeError/RuntimeError/AssertionError/
KeyError), and process-control signals (KeyboardInterrupt/SystemExit)
unchanged. Only domain ValueError-family refusals convert to
SelectedCompilerSourceCompilationFailure.
"""

import pytest

from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
)
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.process_result_builder import (
    FinlandFixedDatePlanRouteAdmissionError,
)
from tests.test_fi_checked_transition_history_ingress_check import (
    _farchive_available,
)
from tests.test_fi_compiled_exact_section_replace import (
    _request,
    _run_process_route,
)


def _drive(monkeypatch: pytest.MonkeyPatch, boom: BaseException) -> None:
    import lawvm.finland.process_pipeline as process_pipeline

    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        lambda *_a, **_k: (_ for _ in ()).throw(boom),
    )


@pytest.mark.parametrize(
    "boom",
    (
        TypeError("synthetic programming type error"),
        IndexError("synthetic index error"),
        RuntimeError("synthetic runtime failure"),
        AttributeError("synthetic attribute error"),
    ),
)
def test_programming_errors_propagate_unwrapped(
    monkeypatch: pytest.MonkeyPatch, boom: BaseException
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    _drive(monkeypatch, boom)
    with pytest.raises(type(boom), match="synthetic"):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )


def test_domain_value_error_still_converts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    _drive(monkeypatch, ValueError("synthetic domain refusal"))
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
    assert type(raised.value.__cause__) is ValueError


def test_process_control_not_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    _drive(monkeypatch, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )


def test_route_admission_refusal_propagates_typed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    _drive(
        monkeypatch,
        FinlandFixedDatePlanRouteAdmissionError(
            "FI_FIXED_DATE_PLAN_ROUTE_SYNTHETIC",
            "synthetic_field",
            "synthetic route refusal",
        ),
    )
    with pytest.raises(FinlandFixedDatePlanRouteAdmissionError):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )


def _drive_with_sink(
    monkeypatch: pytest.MonkeyPatch, boom: BaseException
) -> tuple[list[SelectedCompilerSourceCompilationAccount], BaseException]:
    """Drive the real maintained route with the accounts sink armed."""

    import lawvm.finland.process_pipeline as process_pipeline

    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        lambda *_a, **_k: (_ for _ in ()).throw(boom),
    )
    accounts: list[SelectedCompilerSourceCompilationAccount] = []
    caught: BaseException | None = None
    try:
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
            selected_accounts_out=accounts,
        )
    except BaseException as error:
        caught = error
    assert caught is not None
    return accounts, caught


@pytest.mark.parametrize(
    "boom",
    (
        TypeError("synthetic programming type error"),
        OSError("synthetic io failure"),
    ),
)
def test_passthrough_error_still_publishes_one_unavailable_terminal(
    monkeypatch: pytest.MonkeyPatch, boom: BaseException
) -> None:
    """Refused/errors propagate AND the attempt is closed exactly once."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    accounts, caught = _drive_with_sink(monkeypatch, boom)
    # Original failure identity propagates unchanged.
    assert type(caught) is type(boom)
    # Total accounting: exactly one published terminal, no duplicates.
    assert len(accounts) == 1
    account = accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    assert account.outcome is not SelectedSourceCompilationOutcome.CONSUMED
    # The recorded detail names the original failure verbatim (bounded).
    assert type(boom).__name__ in (account.detail or "")


def test_typed_route_refusal_publishes_one_terminal_and_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    boom = FinlandFixedDatePlanRouteAdmissionError(
        "FI_FIXED_DATE_PLAN_ROUTE_SYNTHETIC", "field", "route refusal"
    )
    accounts, caught = _drive_with_sink(monkeypatch, boom)
    assert type(caught) is FinlandFixedDatePlanRouteAdmissionError
    assert len(accounts) == 1
    assert "FinlandFixedDatePlanRouteAdmissionError" in (
        accounts[0].detail or ""
    )


def test_process_control_publishes_no_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Process termination is no-result: no selected account is minted."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    accounts, caught = _drive_with_sink(monkeypatch, KeyboardInterrupt())
    assert type(caught) is KeyboardInterrupt
    assert accounts == []


def test_failure_during_account_completion_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A completion failure cannot mask itself as a clean terminal."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present")
    import lawvm.finland.compiler_source_selection.process_handoff as handoff_mod

    monkeypatch.setattr(
        handoff_mod,
        "complete_selected_binding_for_exception",
        lambda *_a, **_k: (_ for _ in ()).throw(
            RuntimeError("synthetic completion failure")
        ),
    )
    _drive(monkeypatch, TypeError("synthetic original failure"))
    with pytest.raises((TypeError, RuntimeError)):
        _run_process_route(
            amendment_id="2026/87",
            parent_id="2023/127",
            request=_request(),
            member_sink_present=True,
        )
