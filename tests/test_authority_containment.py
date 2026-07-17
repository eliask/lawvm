"""Authority-containment ratchets (S0, Pro 2026-07-17 §1).

REVERSIBLE-NOW containment. It makes the existing forge-able / backwards authority
surfaces STRUCTURALLY INCAPABLE of authorizing a future strict consolidated-law
write, without changing FI replay/reconstruction behaviour.

The binding invariant: replay authority exists ONLY at an explicit permit
boundary; ``replay_authorized`` defaults false; a landed write NEVER mints
authority; the canonical minter stays terminally ``VERIFIER_ABSENT``.

These tests pin (Pro §1's seven points):

1. ``ExecutionPermit`` / ``PermitStatus`` are NOT in the package public ``__all__``.
2. ``LegacyExecutionPermitV1`` is loadable but permanently non-authorizing.
3. Future strict code can reject the legacy schema exactly.
4. The FI apply outcome is ``ApplyOutcomeConsistency`` EVIDENCE (no authority
   conclusion, ``authorizes_mutation`` hard False, no ``replay_authorized``).
5. An empty write set is ``NO_WRITE_OBSERVED`` (a valid no-op needs an
   independently authorized ``AuthorizedNoOpDisposition``, which cannot authorize).
6. ``mint_execution_permit`` is terminally ``VERIFIER_ABSENT`` (no mint path).
7. Negative reachability: no strict consolidated-law publisher exists, and no
   apply/publication path imports the legacy authority carriers.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import lawvm.core.promotion_chain as promotion_chain
import lawvm.core.promotion_chain_carriers as pcc
from lawvm.core.promotion_chain_carriers import (
    LEGACY_EXECUTION_PERMIT_SCHEMA,
    LegacyExecutionPermitRejected,
    LegacyExecutionPermitV1,
    reject_legacy_execution_permit,
)
from lawvm.finland.apply_replay_authorization import (
    ApplyOutcomeConsistency,
    AuthorizedNoOpDisposition,
    assess_apply_outcome_consistency,
)

_SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "lawvm"


def _src(module_relpath: str) -> str:
    return (_SRC_ROOT / module_relpath).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Point 1 — the mutation-authorizing names are gone from the public surface
# ---------------------------------------------------------------------------


def test_execution_permit_and_permit_status_not_public() -> None:
    for public_all in (pcc.__all__, promotion_chain.__all__):
        assert "ExecutionPermit" not in public_all
        assert "PermitStatus" not in public_all
    # The legacy replacement IS exported (loadable), and so is the rejection helper.
    assert "LegacyExecutionPermitV1" in pcc.__all__
    assert "reject_legacy_execution_permit" in pcc.__all__
    # The old public names are not even importable attributes of the package.
    assert not hasattr(pcc, "ExecutionPermit")
    assert not hasattr(pcc, "PermitStatus")


# ---------------------------------------------------------------------------
# Point 2 — the legacy permit is permanently non-authorizing
# ---------------------------------------------------------------------------


def test_legacy_permit_authorizes_mutation_is_hard_false() -> None:
    # Built WITHOUT running __post_init__ (that requires content-hash fields); the
    # authorizes_mutation property is hard False and never reads permit_status.
    permit = object.__new__(LegacyExecutionPermitV1)
    assert permit.authorizes_mutation is False
    # The property source must not derive authority from permit_status.
    permit_src = _src("core/promotion_chain_carriers/permit.py")
    tree = ast.parse(permit_src)
    prop = _find_property(tree, "LegacyExecutionPermitV1", "authorizes_mutation")
    # The only return in the property body is a bare `return False`.
    returns = [n for n in ast.walk(prop) if isinstance(n, ast.Return)]
    assert len(returns) == 1
    assert isinstance(returns[0].value, ast.Constant)
    assert returns[0].value.value is False


# ---------------------------------------------------------------------------
# Point 3 — future strict code rejects the legacy schema exactly
# ---------------------------------------------------------------------------


def test_reject_legacy_permit_by_instance() -> None:
    permit = object.__new__(LegacyExecutionPermitV1)
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(permit)


def test_reject_legacy_permit_by_schema_string() -> None:
    forged = {"schema": LEGACY_EXECUTION_PERMIT_SCHEMA, "authorizes_mutation": True}
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(forged)


def test_reject_legacy_permit_passes_through_unrelated_mappings() -> None:
    # A decoded mapping that is NOT the legacy schema passes through (the helper
    # fences only the legacy schema); a mapping with no schema is also untouched.
    reject_legacy_execution_permit({"schema": "lawvm.something_else.v1"})
    reject_legacy_execution_permit({})


# ---------------------------------------------------------------------------
# Point 4/5 — the FI apply outcome is EVIDENCE, never authority
# ---------------------------------------------------------------------------


def test_apply_outcome_consistency_is_non_authorizing() -> None:
    evidence = ApplyOutcomeConsistency(
        write_observed=True, boundaries_respected=True, no_blocking_apply_finding=True
    )
    assert evidence.authorizes_mutation is False
    # No authority field survives on the evidence object or its committed row.
    assert not hasattr(evidence, "replay_authorized")
    assert "replay_authorized" not in evidence.to_row()
    assert evidence.to_row()["authorizes_mutation"] is False


def test_empty_write_set_is_no_write_observed_not_authorized() -> None:
    evidence = assess_apply_outcome_consistency(write_receipts=(), findings=())
    assert evidence.consistency_status == "NO_WRITE_OBSERVED"
    assert evidence.consistent is False


def test_authorized_no_op_disposition_cannot_authorize() -> None:
    disp = AuthorizedNoOpDisposition(reason="pilot")
    assert disp.authorizes_mutation is False
    # No independent no-op authority issuer exists yet, so it can never authorize.
    assert disp.independently_authorized is False


# ---------------------------------------------------------------------------
# Point 6 — mint_execution_permit is terminally VERIFIER_ABSENT (no mint path)
# ---------------------------------------------------------------------------


def test_minter_has_no_mint_path_and_is_verifier_absent() -> None:
    mint_src = _src("core/promotion_chain_carriers/mint.py")
    # The minter must never build a minted (granting) result: it is rejection-only.
    assert "PermitMintResult.minted(" not in mint_src
    assert ".minted(" not in mint_src
    assert "PermitMintStatus.MINTED" not in mint_src
    # Its terminal disposition is a VERIFIER_ABSENT rejection.
    assert "VERIFIER_ABSENT" in mint_src


# ---------------------------------------------------------------------------
# Point 7 — negative reachability
# ---------------------------------------------------------------------------

# Modules that legitimately DEFINE / re-export the legacy carrier package. Every
# OTHER production module must not import it — no apply path, no publication path.
_CARRIER_PACKAGE_ALLOWLIST = {
    "core/promotion_chain.py",
    "core/promotion_chain_carriers/__init__.py",
    "core/promotion_chain_carriers/permit.py",
    "core/promotion_chain_carriers/mint.py",
}


def _iter_src_modules() -> list[Path]:
    return [p for p in _SRC_ROOT.rglob("*.py") if p.is_file()]


def _module_key(path: Path) -> str:
    return str(path.relative_to(_SRC_ROOT))


def test_no_production_module_imports_the_legacy_authority_carrier() -> None:
    """No production module (outside the carrier package) imports the legacy
    permit carrier. The apply/replay/certificate paths in particular must not —
    that is the structural fence: the legacy authority carrier is unreachable
    from any code that could publish a strict consolidated-law artifact."""
    offenders: list[str] = []
    for path in _iter_src_modules():
        key = _module_key(path)
        if key in _CARRIER_PACKAGE_ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        if "LegacyExecutionPermitV1" in text or "ExecutionPermit(" in text:
            offenders.append(key)
    assert offenders == [], (
        "legacy execution-permit carrier reached by production module(s): "
        f"{offenders}; the legacy authority carrier must stay unreachable from "
        "apply/publication paths (authority containment §1.7)"
    )


def test_apply_and_certificate_paths_do_not_import_legacy_permit() -> None:
    # Explicit spot-check of the FI apply/replay/certificate waist.
    for relpath in (
        "finland/apply_replay_authorization.py",
        "finland/apply_resolved_op.py",
        "finland/replay_entrypoint.py",
        "finland/replay_products.py",
        "tools/certificate_bundle.py",
    ):
        text = _src(relpath)
        assert "LegacyExecutionPermitV1" not in text, relpath
        assert "mint_execution_permit" not in text, relpath
        assert "ExecutionPermit" not in text, relpath


# Names that a strict consolidated-law PUBLISHER would plausibly carry. TODAY no
# such function exists — the whole vertical is dry-run only. This ratchet pins the
# non-existence: adding a strict consolidated-law write forces a conscious update
# here (and routing it through an explicit permit boundary), not a silent slip.
_FORBIDDEN_STRICT_PUBLISHER_DEFS = (
    "publish_strict_consolidated",
    "publish_consolidated_law",
    "mint_strict_consolidated",
    "write_strict_consolidated",
    "write_consolidated_law",
    "commit_consolidated_law",
    "commit_strict_consolidated",
    "emit_strict_consolidated_law",
    "publish_strict_consolidated_law",
)


def test_no_strict_consolidated_law_publisher_exists() -> None:
    """Negative existence: no function constructs / publishes a strict
    consolidated-law artifact anywhere in the tree yet. A landed write can never
    mint authority, so there must be nothing that publishes strict law today."""
    found: list[str] = []
    for path in _iter_src_modules():
        text = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(text)
        except SyntaxError:  # pragma: no cover - defensive
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(node.name.startswith(f) for f in _FORBIDDEN_STRICT_PUBLISHER_DEFS):
                    found.append(f"{_module_key(path)}::{node.name}")
    assert found == [], (
        "a strict consolidated-law publisher appeared: "
        f"{found}; such a write must be gated at an explicit permit-acceptance "
        "boundary (not a landed-result authority), and this ratchet must be "
        "consciously updated when that boundary is designed (authority containment §1.7)"
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _find_property(
    tree: ast.Module, class_name: str, prop_name: str
) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == prop_name:
                    return item
    raise AssertionError(f"{class_name}.{prop_name} not found")
