"""CERT-13 emit-side registry-disposition gate (writer fail-closed).

Exercises :func:`enforce_emit_registry_disposition` synthetically (no corpus):
the writer must refuse to commit a residual/finding row whose diagnostic code is
unregistered, whose engine profile disposition is missing, or whose
``profile_effect`` softens a matrix ``blocks`` down to ``permits``; and must pass
a registered blocking code and a registered non-blocking code.

HONESTY: this asserts WRITER REFUSAL only. It says nothing about the independent
substrate checker's correctness or about certificate reliance.
"""

from __future__ import annotations

import pytest

from lawvm.tools.certificate_bundle import (
    EMIT_REGISTRY_DISPOSITION_GATE,
    PROFILE_ID,
    CertEmitDispositionRefusal,
    enforce_emit_registry_disposition,
)

_REGISTERED = frozenset({"REG.BLOCKS", "REG.PERMITS", "REG.QUALIFIES"})
_DISPOSITION = {
    "REG.BLOCKS": "blocks",
    "REG.PERMITS": "permits",
    "REG.QUALIFIES": "qualifies",
}


def _residual(code: str, effect: str | None) -> dict[str, object]:
    row: dict[str, object] = {"diagnostic_code": code, "kind": "failed_operation"}
    if effect is not None:
        row["profile_effect"] = {PROFILE_ID: effect}
    return row


def _finding(code: str) -> dict[str, object]:
    return {"diagnostic_code": code, "role": "violation", "blocking": True}


def _run(*, findings=(), residuals=()) -> None:
    enforce_emit_registry_disposition(
        finding_rows=list(findings),
        residual_rows=list(residuals),
        registered_codes=_REGISTERED,
        disposition_by_code=_DISPOSITION,
    )


def test_registered_blocking_code_passes() -> None:
    # A registered blocking code, stamped with its matrix disposition, is emitted.
    _run(
        findings=[_finding("REG.BLOCKS")],
        residuals=[_residual("REG.BLOCKS", "blocks")],
    )


def test_registered_nonblocking_code_passes() -> None:
    # A registered permitting/qualifying code is emitted without refusal.
    _run(
        residuals=[
            _residual("REG.PERMITS", "permits"),
            _residual("REG.QUALIFIES", "qualifies"),
        ],
    )


def test_unregistered_blocking_code_refused() -> None:
    with pytest.raises(CertEmitDispositionRefusal) as exc:
        _run(residuals=[_residual("NOT.REGISTERED", "blocks")])
    assert EMIT_REGISTRY_DISPOSITION_GATE in str(exc.value)
    assert "unregistered" in str(exc.value)


def test_unregistered_finding_code_refused() -> None:
    # The gate covers the finding ledger, not just residuals.
    with pytest.raises(CertEmitDispositionRefusal):
        _run(findings=[_finding("NOT.REGISTERED")])


def test_missing_disposition_refused() -> None:
    # Registered in the code set but absent from the disposition matrix.
    with pytest.raises(CertEmitDispositionRefusal) as exc:
        enforce_emit_registry_disposition(
            finding_rows=[],
            residual_rows=[_residual("REG.BLOCKS", "blocks")],
            registered_codes=_REGISTERED,
            disposition_by_code={"REG.PERMITS": "permits"},  # REG.BLOCKS missing
        )
    assert "disposition is missing" in str(exc.value)


def test_softening_blocks_to_permits_refused() -> None:
    # A profile_effect that demotes a matrix `blocks` to `permits` is refused.
    with pytest.raises(CertEmitDispositionRefusal) as exc:
        _run(residuals=[_residual("REG.BLOCKS", "permits")])
    assert EMIT_REGISTRY_DISPOSITION_GATE in str(exc.value)
    assert "permits" in str(exc.value)


def test_softening_blocks_to_qualifies_allowed() -> None:
    # blocks -> qualifies is a legitimate profile-gated downgrade, not refused.
    _run(residuals=[_residual("REG.BLOCKS", "qualifies")])


def test_empty_code_refused() -> None:
    with pytest.raises(CertEmitDispositionRefusal):
        _run(residuals=[_residual("", "blocks")])
