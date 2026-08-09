"""Typed metadata invariants for the non-granting authorization carrier."""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.execution_authorization import ExecutionAuthorization


def _authorization(
    *,
    authorization_status: str = "blocked",
    required_proofs: tuple[str, ...] = ("phase_local_replay_authorization",),
    safe_default: str = "block_until_phase_local_gate",
) -> ExecutionAuthorization:
    return ExecutionAuthorization(
        executable=False,
        effect_execution_authorization=False,
        authorization_status=authorization_status,
        authorization_rule_id="rule-1",
        owner_phase="apply",
        strict_disposition="block",
        required_proofs=required_proofs,
        safe_default=safe_default,
    )


def test_authorization_rejects_untyped_status_and_safe_default() -> None:
    with pytest.raises(TypeError, match="authorization_status.*string"):
        _authorization(authorization_status=cast(Any, 42))
    with pytest.raises(TypeError, match="safe_default.*string"):
        _authorization(safe_default=cast(Any, 1))


def test_authorization_rejects_untyped_proof_sequences_and_items() -> None:
    with pytest.raises(TypeError, match="required_proofs.*tuple"):
        _authorization(required_proofs=cast(Any, "proof"))
    with pytest.raises(TypeError, match="required_proofs.*strings"):
        _authorization(required_proofs=cast(Any, (1,)))


def test_authorization_keeps_valid_non_granting_metadata_typed() -> None:
    authorization = _authorization()
    assert authorization.effect_execution_authorization is False
    assert authorization.required_proofs == ("phase_local_replay_authorization",)
    assert authorization.safe_default == "block_until_phase_local_gate"
