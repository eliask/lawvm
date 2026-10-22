"""Typed failure retaining a completed §13.3 selected compilation account (W3A C1v4).

Observation-only — does not wire ``process_pipeline`` or mint replay authority.
Sinkless callers retrieve the terminal account (and optional staged/read
evidence) from this exception after a bound selected attempt fails.
"""

from __future__ import annotations

from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
)


class SelectedCompilerSourceCompilationFailure(Exception):
    """Bound selected-attempt failure retaining the §13.3 compilation account.

    Ordinary sinkless callers retrieve ``account`` (and optional staged/read
    evidence) from this exception. Preserve the original failure via
    ``raise ... from original`` / ``__cause__``; also expose ``cause`` property
    returning ``__cause__``.
    """

    __slots__ = ("account", "staged_result", "detail")

    def __init__(
        self,
        *,
        account: SelectedCompilerSourceCompilationAccount,
        staged_result: object | None = None,
        detail: str | None = None,
    ) -> None:
        if type(account) is not SelectedCompilerSourceCompilationAccount:
            raise TypeError(
                "selected compilation failure requires "
                "SelectedCompilerSourceCompilationAccount"
            )
        self.account = account
        self.staged_result = staged_result
        self.detail = detail
        outcome = account.outcome.value
        amendment_id = account.selected_amendment_id
        super().__init__(
            f"SELECTED_COMPILER_SOURCE_COMPILATION_FAILED: "
            f"{outcome}:{amendment_id}"
        )

    @property
    def cause(self) -> BaseException | None:
        return self.__cause__
