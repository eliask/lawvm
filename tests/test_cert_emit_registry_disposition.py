"""CERT-13 emit-side registry-disposition gate (writer fail-closed).

Exercises :func:`enforce_emit_registry_disposition` synthetically (no corpus):
the writer must refuse to commit a residual/finding row whose diagnostic code is
unregistered, whose engine profile disposition is missing, or whose
``profile_effect`` softens a matrix ``blocks`` down to ``permits``; and must pass
a registered blocking code and a registered non-blocking code.

The final section drives a VIOLATING row through the REAL
:func:`build_certificate_bundle` production path (real 482/2024 replay
products) and proves the wired call site fails closed — a
:class:`CertEmitDispositionRefusal` raised at the emit boundary, BEFORE any
residual/finding ledger root is committed (never a downstream self-check), plus
a positive build proving no false-refuse. These real-corpus tests skip when
``data/finlex.farchive`` is absent.

HONESTY: this asserts WRITER REFUSAL only. It says nothing about the independent
substrate checker's correctness or about certificate reliance.
"""

from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
import lawvm.tools.certificate_bundle as cb
from lawvm.tools.certificate_bundle import (
    EMIT_REGISTRY_DISPOSITION_GATE,
    PROFILE_ID,
    SOURCE_ANCHOR_UNAVAILABLE_CODE,
    BundleSelfCheckError,
    CertEmitDispositionRefusal,
    build_certificate_bundle,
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


# ---------------------------------------------------------------------------
# Production-path liveness: drive a VIOLATING row through the REAL
# ``build_certificate_bundle`` and prove CERT-13 refuses at the emit boundary,
# BEFORE any residual/finding ledger root is committed. The synthetic tests
# above call the helper directly; these prove the wired call site fires.
# ---------------------------------------------------------------------------

_CORPUS = resolve_farchive_path("finlex.farchive")[0]
_corpus_skip = pytest.mark.skipif(
    not _CORPUS.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus CERT-13 liveness tests",
)

# 482/2024 (fixed-term with extension) is the module's canonical real-corpus
# bundle fixture (see tests/test_certificate_bundle.py) — a green build that
# naturally emits CERT.SOURCE_ANCHOR_UNAVAILABLE residuals for its
# diff-derived, byte-anchor-less transitions. That bundle-local code is
# residual-only (never a replay finding), so desyncing it from the pinned
# registry drives the gate WITHOUT tripping the earlier finding-registration
# (§3.5) or blocking-finding-softening (§5.4) guards.
_LIVENESS_STATUTE = "482/2024"


@_corpus_skip
def test_production_path_refuses_unregistered_residual_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A regression that drops a live code from the pinned registry is REFUSED.

    Perturb ONE real policy input — the §3.5 diagnostic registry — so the
    bundle-local ``CERT.SOURCE_ANCHOR_UNAVAILABLE`` code the writer genuinely
    emits is no longer registered, while the engine-derived disposition matrix
    (untouched) still disposes it. The REAL ``build_certificate_bundle`` then
    constructs that residual row from real 482/2024 replay products and reaches
    the wired ``enforce_emit_registry_disposition`` call, which must fail closed.

    This is a WRITER REFUSAL at the emit boundary, not a later self-check: the
    refusal is a :class:`CertEmitDispositionRefusal` (never a
    :class:`BundleSelfCheckError`) raised BEFORE any residual/finding ledger
    root is committed, so no bundle artifact is ever written.
    """
    real_build_registry = cb.build_diagnostic_registry_rows

    def _registry_missing_source_anchor(profile_fields):  # type: ignore[no-untyped-def]
        return [
            row
            for row in real_build_registry(profile_fields)
            if row["code"] != SOURCE_ANCHOR_UNAVAILABLE_CODE
        ]

    monkeypatch.setattr(
        cb, "build_diagnostic_registry_rows", _registry_missing_source_anchor
    )

    out = tmp_path / "bundle"
    with pytest.raises(CertEmitDispositionRefusal) as exc:
        build_certificate_bundle(
            _LIVENESS_STATUTE,
            out,
            granularity="section",
            graph_store_root=tmp_path / "graph",
        )

    # The refusal names the gate, the emitted code, and the unregistered reason.
    message = str(exc.value)
    assert EMIT_REGISTRY_DISPOSITION_GATE in message
    assert SOURCE_ANCHOR_UNAVAILABLE_CODE in message
    assert "unregistered" in message

    # It is the emit-gate refusal, NOT a downstream verify self-check.
    assert not isinstance(exc.value, BundleSelfCheckError)

    # The refusal precedes any ledger-root commit: the writer emitted no
    # residual/finding ledger (indeed no bundle files at all).
    assert not (out / "residue").exists()
    written = [p for p in out.rglob("*") if p.is_file()] if out.exists() else []
    assert written == [], f"refusal must precede emission; found {written!r}"


@_corpus_skip
def test_production_path_builds_legitimate_bundle_without_false_refuse(
    tmp_path: Path,
) -> None:
    """The unperturbed real inputs still build — CERT-13 does not false-refuse.

    A legitimate 482/2024 bundle (every emitted code registered, dispositions
    engine-derived) passes the emit gate and writes a complete bundle. This
    pins that the gate refuses ONLY a genuine violation, never a clean build.
    """
    out = tmp_path / "bundle_ok"
    result = build_certificate_bundle(
        _LIVENESS_STATUTE,
        out,
        granularity="section",
        graph_store_root=tmp_path / "graph_ok",
    )
    # The ledger roots were committed (the emit gate did not refuse).
    assert (out / "residue" / "residuals.jsonl").is_file()
    assert (out / "residue" / "findings.jsonl").is_file()
    assert result.residual_count > 0
    assert "residual_root" in result.roots
    assert "finding_root" in result.roots
    # Current 482/2024 source-anchor obligations qualify; the status is still
    # COMPUTED from the emitted rows, not chosen by the writer.
    assert result.certificate_status == "qualified"
