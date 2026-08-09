"""Typed metadata invariants for source-chain completeness accounting."""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.source_completeness import SourceCompletenessStatus


def _status(
    *,
    jurisdiction: str = "fi",
    statute_id: str = "2001/1234",
    owner_phase: str = "source_chain_elaboration",
    safe_default: str = "diagnostic_only",
    forbidden_shortcuts: tuple[str, ...] = ("as_replay_authorization",),
) -> SourceCompletenessStatus:
    return SourceCompletenessStatus(
        jurisdiction=jurisdiction,
        statute_id=statute_id,
        chain_length=2,
        source_available=1,
        dates_available=2,
        owner_phase=owner_phase,
        safe_default=safe_default,
        forbidden_shortcuts=forbidden_shortcuts,
    )


def test_source_completeness_rejects_untyped_strings() -> None:
    with pytest.raises(TypeError, match="jurisdiction.*string"):
        _status(jurisdiction=cast(Any, 1))
    with pytest.raises(TypeError, match="statute_id.*string"):
        _status(statute_id=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        _status(safe_default=cast(Any, 1))


def test_source_completeness_rejects_untyped_shortcut_items() -> None:
    with pytest.raises(TypeError, match="forbidden_shortcuts.*strings"):
        _status(forbidden_shortcuts=cast(Any, (1,)))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        _status(forbidden_shortcuts=cast(Any, ["as_replay_authorization"]))


def test_source_completeness_keeps_optional_statute_id_typed() -> None:
    status = _status(statute_id="")
    assert status.statute_id == ""
    assert status.row_id == "fi:unknown:source-completeness"
    assert status.forbidden_shortcuts == ("as_replay_authorization",)
