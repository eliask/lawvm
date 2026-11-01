"""One compile attempt builds one timeline input account."""

import lawvm.core.timeline as timeline_module
import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import compile_timelines, compile_timelines_ex


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="test/input-account-once",
        title="Input account once",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def test_compile_attempt_builds_the_input_account_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each entry calls the builder once and keeps the same serving map."""

    base = _statute()
    supported = compile_timelines(base, [])
    real = timeline_module._build_timeline_compilation_input_account
    calls = 0
    built: list[object] = []

    def counting(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        account = real(*args, **kwargs)
        built.append(account)
        return account

    for function in (
        timeline_module.compile_timelines,
        timeline_module.compile_timelines_ex,
        timeline_module._compile_timelines_owner,
    ):
        defaults = function.__kwdefaults__
        assert defaults is not None
        monkeypatch.setitem(defaults, "_build_input_account", counting)

    direct = compile_timelines(base, [])
    assert calls == 1
    assert direct == supported

    calls = 0
    built.clear()
    extended = compile_timelines_ex(base, [])
    assert calls == 1
    assert built[0] is extended.input_account
    assert extended.complete_history_input_account.legacy_input_account is built[0]
    assert dict(extended.timelines) == supported

    calls = 0
    built.clear()
    hooked = compile_timelines_ex(base, [], _build_input_account=counting)
    assert calls == 1
    assert hooked.input_account is built[0]
    assert dict(hooked.timelines) == supported
