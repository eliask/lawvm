"""Synthetic unit tests for §13.3 selected compilation failure carrier (W3A C1v4)."""

import pytest

from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    build_selected_compilation_account_read_unavailable,
)
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)

_AMENDMENT = "2026/87"
_PARENT = "2023/127"


def test_failure_retains_read_unavailable_account() -> None:
    account = build_selected_compilation_account_read_unavailable(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        detail="synthetic read miss",
    )
    failure = SelectedCompilerSourceCompilationFailure(account=account)
    assert failure.account.outcome is SelectedSourceCompilationOutcome.READ_UNAVAILABLE
    assert failure.account.selected_amendment_id == _AMENDMENT
    assert str(failure.account.outcome.value) in str(failure)
    assert _AMENDMENT in str(failure)


def test_failure_preserves_original_cause() -> None:
    account = build_selected_compilation_account_read_unavailable(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    original = ValueError("resolve refused pair and gap")
    try:
        raise SelectedCompilerSourceCompilationFailure(
            account=account,
            detail="resolve gate",
        ) from original
    except SelectedCompilerSourceCompilationFailure as failure:
        assert failure.__cause__ is original
        assert failure.cause is original
    else:
        raise AssertionError("expected SelectedCompilerSourceCompilationFailure")


def test_failure_rejects_non_account() -> None:
    from typing import cast

    with pytest.raises(TypeError, match="SelectedCompilerSourceCompilationAccount"):
        SelectedCompilerSourceCompilationFailure(
            account=cast(SelectedCompilerSourceCompilationAccount, object())
        )
