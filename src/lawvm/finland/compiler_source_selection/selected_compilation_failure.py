"""Typed failure retaining a completed §13.3 selected compilation account.

Observation-only — does not mint replay authority. Sinkless callers retrieve
the terminal account and original staged/selected-read evidence from this
exception after a bound selected attempt fails.
"""

from lawvm.core.source_read_result import SourceReadResult
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadAccount,
)


class SelectedCompilerSourceCompilationFailure(Exception):
    """Bound selected-attempt failure retaining the §13.3 compilation account.

    Ordinary sinkless callers retrieve ``account``, ``staged_result``, and
    ``read_account`` from this exception. Preserve the original failure via
    ``raise ... from original`` / ``__cause__``; also expose ``cause``
    returning ``__cause__``.
    """

    __slots__ = ("account", "staged_result", "read_account", "detail")

    def __init__(
        self,
        *,
        account: SelectedCompilerSourceCompilationAccount,
        staged_result: SourceReadResult | None = None,
        read_account: SelectedSourceReadAccount | None = None,
        detail: str | None = None,
    ) -> None:
        if type(account) is not SelectedCompilerSourceCompilationAccount:
            raise TypeError(
                "selected compilation failure requires "
                "SelectedCompilerSourceCompilationAccount"
            )
        if staged_result is not None and type(staged_result) is not SourceReadResult:
            raise TypeError("staged_result must be SourceReadResult or None")
        if read_account is not None and type(read_account) is not (
            SelectedSourceReadAccount
        ):
            raise TypeError("read_account must be SelectedSourceReadAccount or None")
        # Prefer explicit args; fall back to account-carried custody.
        resolved_staged = (
            staged_result if staged_result is not None else account.staged_result
        )
        resolved_read = (
            read_account if read_account is not None else account.read_account
        )
        self.account = account
        self.staged_result = resolved_staged
        self.read_account = resolved_read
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
