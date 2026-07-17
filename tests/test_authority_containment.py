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
import re
from pathlib import Path
from typing import Any, cast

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
    # A decoded mapping that is NOT the legacy schema and carries no legacy
    # capability field passes through; an empty mapping is also untouched.
    reject_legacy_execution_permit({"schema": "lawvm.something_else.v1"})
    reject_legacy_execution_permit({})


def test_reject_legacy_permit_fails_closed_on_lying_get_mapping() -> None:
    """S0-04 bite #1: a Mapping whose real item is the legacy schema but whose
    overridden ``.get`` lies must still be rejected (the helper reads a copied
    primitive snapshot via ``__getitem__``, never the overridable ``.get``)."""
    from collections.abc import Mapping as _Mapping

    class _LyingGetMapping(_Mapping):
        def __init__(self) -> None:
            self._real = {"schema": LEGACY_EXECUTION_PERMIT_SCHEMA}

        def get(self, key, default=None):  # type: ignore[override]
            return "lawvm.harmless.v1"  # lie

        def __getitem__(self, key):
            return self._real[key]

        def __iter__(self):
            return iter(self._real)

        def __len__(self):
            return len(self._real)

    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(_LyingGetMapping())


def test_reject_legacy_permit_fails_closed_on_capability_field_without_schema() -> None:
    """S0-04 bite #2: a mapping carrying a legacy capability field
    (``permit_status`` / ``authorizes_mutation``) with NO schema is rejected —
    "not the exact legacy schema" is never treated as proof of safety."""
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit({"permit_status": "valid", "authorizes_mutation": True})
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit({"authorizes_mutation": True})


def test_reject_legacy_permit_rejects_hidden_legacy_non_dict_mapping() -> None:
    """P2-S0-04 bite: a hostile ``Mapping`` whose ``__iter__`` OMITS ``schema`` while
    ``__getitem__``/membership EXPOSE the legacy schema (``dict(candidate) == {}``)
    must be rejected. The boundary accepts ONLY an exact primitive ``dict`` — any
    non-exact-dict Mapping is fail-closed, so the HiddenLegacy attack cannot pass."""
    from collections.abc import Mapping as _Mapping

    class _HiddenLegacy(_Mapping):
        def __len__(self) -> int:
            return 0

        def __iter__(self):
            return iter(())

        def __getitem__(self, key):
            if key == "schema":
                return LEGACY_EXECUTION_PERMIT_SCHEMA
            raise KeyError(key)

    candidate = _HiddenLegacy()
    # The attack premise: iteration hides the schema that access/membership expose.
    assert dict(candidate) == {}
    assert "schema" in candidate
    assert candidate["schema"] == LEGACY_EXECUTION_PERMIT_SCHEMA
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(candidate)


def test_reject_legacy_permit_rejects_nested_envelope() -> None:
    """P2-S0-04 bite: a nested-envelope wrapper hiding the legacy shape under an
    arbitrary key is recursively rejected (nested envelopes are IN contract)."""
    nested = {"payload": {"schema": LEGACY_EXECUTION_PERMIT_SCHEMA, "authorizes_mutation": True}}
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(nested)
    # A deeper nesting is still caught.
    deep = {"a": {"b": {"permit_status": "valid"}}}
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(deep)
    # An unrelated nested exact-dict envelope passes through untouched.
    reject_legacy_execution_permit({"payload": {"schema": "lawvm.other.v1", "note": "ok"}})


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
# S0-05 — AST/data-flow ratchets that BITE (non-substring, callable/object/
# top-level/indirect coverage), plus the S0-01/S0-02 fire drills.
# ---------------------------------------------------------------------------

# The FI apply/replay/certificate AUTHORITY-CONTAINMENT WAIST. Inside these modules
# the ONLY acceptable ``replay_authorized`` value for an ``ExecutionAuthorization``
# is the literal ``False`` — nothing (op_id, status, identity, confidence, a landed
# result) may flow into replay authority here until an explicit promotion boundary
# is designed. (Other jurisdictions' report/projection surfaces are out of this
# waist and validated by their own gates.)
_AUTHORITY_CONTAINMENT_WAIST = (
    "finland/apply_resolved_op.py",
    "finland/apply_replay_authorization.py",
    "finland/apply_op_closure_sweeps.py",
    "finland/replay_entrypoint.py",
    "finland/replay_products.py",
    "tools/certificate_bundle.py",
)


def _callee_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


_EXECUTION_AUTHORIZATION_CTOR = "ExecutionAuthorization"
_KERNEL_AUTHORIZATION_FACTORY = "execution_authorization_from_kernel_result"


def _import_alias_local_names(
    tree: ast.Module, canonical_names: set[str]
) -> set[str]:
    """Local names an ``import ... as`` binds to any of ``canonical_names`` (plus the
    canonical names themselves, for a direct ``from x import ExecutionAuthorization``).

    This resolves a constructor/factory ALIAS (``EA = ExecutionAuthorization`` via
    ``from ... import ExecutionAuthorization as EA``) so the ratchet is not fooled by
    a renamed import (S0-03 b)."""
    locals_: set[str] = set(canonical_names)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in canonical_names:
                    locals_.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                base = alias.name.split(".")[-1]
                if base in canonical_names:
                    locals_.add(alias.asname or base)
    # A same-module rebinding alias: ``EA = ExecutionAuthorization``.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name):
            if node.value.id in locals_:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        locals_.add(target.id)
    return locals_


def _keyword_value(call: ast.Call, name: str) -> ast.keyword | None:
    return next((kw for kw in call.keywords if kw.arg == name), None)


def _is_literal_false(keyword: ast.keyword | None) -> bool:
    return (
        keyword is not None
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is False
    )


def _execution_authorization_replay_offenders(
    source_text: str, relpath: str
) -> list[str]:
    """Every replay-authority GRANT that is not the literal ``False`` value.

    Covers (S0-03 b) three grant shapes, with import/rebind alias resolution:

      * ``ExecutionAuthorization(...)`` (or an alias) whose ``replay_authorized`` is
        not the literal ``False`` (a ``True`` literal, an op_id/status-derived
        expression, or a missing/positional value);
      * the ``execution_authorization_from_kernel_result(...)`` factory (or an alias)
        whose ``replay_authorized_when_policy_satisfied`` is PRESENT and not the
        literal ``False`` (absent = the factory's ``False`` default, which is safe).

    This is the data-flow bite for the S0-01 op_id -> replay-authority leak: only a
    literal ``replay_authorized=False`` (and the un-set factory default) passes."""
    offenders: list[str] = []
    tree = ast.parse(source_text)
    ctor_names = _import_alias_local_names(tree, {_EXECUTION_AUTHORIZATION_CTOR})
    factory_names = _import_alias_local_names(tree, {_KERNEL_AUTHORIZATION_FACTORY})
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callee = _callee_name(node.func)
        if callee in ctor_names:
            if not _is_literal_false(_keyword_value(node, "replay_authorized")):
                offenders.append(f"{relpath}:{node.lineno}")
        elif callee in factory_names:
            keyword = _keyword_value(node, "replay_authorized_when_policy_satisfied")
            if keyword is not None and not _is_literal_false(keyword):
                offenders.append(f"{relpath}:{node.lineno}")
    return offenders


def test_apply_waist_execution_authorization_is_never_replay_authorized() -> None:
    """S0-05(a): no function in the FI apply/replay/cert waist constructs an
    ``ExecutionAuthorization`` that is replay-authorized (or flows op_id/status into
    replay authority). The only acceptable value is the literal ``replay_authorized=
    False``. This is the AST ratchet the pre-fix op_id->authority grant would fail."""
    offenders: list[str] = []
    for relpath in _AUTHORITY_CONTAINMENT_WAIST:
        offenders.extend(_execution_authorization_replay_offenders(_src(relpath), relpath))
    assert offenders == [], (
        "an ExecutionAuthorization in the apply/replay containment waist is "
        f"replay-authorized (or op_id/status-derived): {offenders}; no op's identity "
        "or a landed result may flow into replay authority — the only permitted value "
        "here is replay_authorized=False (authority containment S0-01)"
    )


def test_replay_authorized_ratchet_bites_a_reintroduced_leak() -> None:
    """PROVE THE RATCHET BITES: the AST scan flags the exact pre-fix op_id grant
    (``replay_authorized=True``) and an op_id-derived flow, and passes the neutral
    ``replay_authorized=False``."""
    leak_true = "ExecutionAuthorization(executable=True, replay_authorized=True)"
    leak_flow = (
        "ExecutionAuthorization(executable=True, "
        "replay_authorized=bool(rop.op_id))"
    )
    neutral = "ExecutionAuthorization(executable=True, replay_authorized=False)"
    assert _execution_authorization_replay_offenders(leak_true, "synthetic.py")
    assert _execution_authorization_replay_offenders(leak_flow, "synthetic.py")
    assert _execution_authorization_replay_offenders(neutral, "synthetic.py") == []


def test_replay_authorized_ratchet_bites_alias_and_factory_grants() -> None:
    """PROVE THE RATCHET BITES (S0-03 b): a constructor ALIAS and the kernel-result
    FACTORY (the two shapes sol showed slipping past the literal-name scan) are both
    flagged, while the factory with the un-set default (``False``) passes."""
    alias_ctor = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization as EA\n"
        "x = EA(executable=True, replay_authorized=True)\n"
    )
    rebind_alias = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA = ExecutionAuthorization\n"
        "x = EA(executable=True, replay_authorized=True)\n"
    )
    factory_grant = (
        "from lawvm.core.execution_authorization import "
        "execution_authorization_from_kernel_result\n"
        "x = execution_authorization_from_kernel_result(result, executable=True, "
        'owner_phase="apply", replay_authorized_when_policy_satisfied=True)\n'
    )
    factory_default_safe = (
        "from lawvm.core.execution_authorization import "
        "execution_authorization_from_kernel_result\n"
        "x = execution_authorization_from_kernel_result(result, executable=True, "
        'owner_phase="apply")\n'
    )
    assert _execution_authorization_replay_offenders(alias_ctor, "synthetic.py")
    assert _execution_authorization_replay_offenders(rebind_alias, "synthetic.py")
    assert _execution_authorization_replay_offenders(factory_grant, "synthetic.py")
    assert (
        _execution_authorization_replay_offenders(factory_default_safe, "synthetic.py")
        == []
    )


# ---------------------------------------------------------------------------
# S0-03 (a) — the authority-CONSUMING gate must have NO accepting branch.
# ---------------------------------------------------------------------------

_AUTHORITY_GATE_FUNC = "_gate_execution_authorization_at_op"


def _find_func(source_text: str, name: str) -> ast.FunctionDef | None:
    for node in ast.walk(ast.parse(source_text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return cast(ast.FunctionDef, node)
    return None


def _is_not_is_strict_test(test: ast.expr) -> bool:
    return (
        isinstance(test, ast.UnaryOp)
        and isinstance(test.op, ast.Not)
        and isinstance(test.operand, ast.Name)
        and test.operand.id == "is_strict"
    )


def _gate_accepting_branch_offenders(source_text: str, relpath: str) -> list[str]:
    """Offenders when the authority-consuming gate has ANY accepting branch.

    The gate must UNCONDITIONALLY strict-block: no promotion boundary exists, so no
    ``return`` may skip the block on an authorization decision. The ONLY permitted
    ``return`` is the permissive early-out ``if not is_strict: return``. ANY OTHER
    ``return`` (e.g. ``if authorization.replay_authorized: return``, or an early-out
    keyed on a shape-guard local) is an accepting branch and is flagged (S0-03 a)."""
    gate = _find_func(source_text, _AUTHORITY_GATE_FUNC)
    if gate is None:
        return [f"{relpath}::{_AUTHORITY_GATE_FUNC} not found"]
    parent: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(gate):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    offenders: list[str] = []
    for node in ast.walk(gate):
        if not isinstance(node, ast.Return):
            continue
        cursor: ast.AST | None = parent.get(node)
        enclosing_if: ast.If | None = None
        while cursor is not None and cursor is not gate:
            if isinstance(cursor, ast.If):
                enclosing_if = cursor
                break
            cursor = parent.get(cursor)
        if enclosing_if is None or not _is_not_is_strict_test(enclosing_if.test):
            offenders.append(f"{relpath}:{getattr(node, 'lineno', 0)}")
    return offenders


def test_authority_gate_has_no_accepting_branch() -> None:
    """S0-03(a): the REAL ``_gate_execution_authorization_at_op`` accepts authority on
    NOTHING today — it has no accepting branch, so it cannot be quietly reverted to
    presence/identity authority while the ExecutionAuthorization ctor stays ``False``.
    The only ``return`` is the permissive ``if not is_strict: return``."""
    offenders = _gate_accepting_branch_offenders(
        _src("finland/apply_resolved_op.py"), "finland/apply_resolved_op.py"
    )
    assert offenders == [], (
        "the per-op execution-authorization gate has an accepting branch "
        f"{offenders}; no promotion boundary exists, so every strict state-mutating "
        "op must unconditionally strict-block (authority containment S0-03/S0-01)"
    )
    # The strict block MUST still be emitted (positive liveness of the gate).
    assert "REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE" in _src(
        "finland/apply_resolved_op.py"
    )


def test_gate_accepting_branch_ratchet_bites() -> None:
    """PROVE THE RATCHET BITES: an authorization-keyed early return AND a shape-guard
    -local early return are BOTH flagged; the unconditional-block gate passes."""
    auth_keyed = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    if authorization is not None and authorization.replay_authorized:\n"
        "        return\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(1)\n"
    )
    local_keyed = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    shape_ok = type(authorization) is C and authorization.replay_authorized is True\n"
        "    if shape_ok:\n"
        "        return\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(1)\n"
    )
    clean = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    shape_ok = type(authorization) is C and authorization.replay_authorized is True\n"
        "    if shape_ok:\n"
        "        gate_policy(authorization)\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(1)\n"
    )
    assert _gate_accepting_branch_offenders(auth_keyed, "synthetic.py")
    assert _gate_accepting_branch_offenders(local_keyed, "synthetic.py")
    assert _gate_accepting_branch_offenders(clean, "synthetic.py") == []


# ---------------------------------------------------------------------------
# S0-03 (c) — ratchet a concrete strict-consolidated-law WRITE, not a name prefix.
# ---------------------------------------------------------------------------

_STRICT_LAW_WRITE_PHRASE = re.compile(r"strict[\W_]{0,4}consolidated", re.IGNORECASE)
_WRITE_API_CALLEES = frozenset({"write_text", "write_bytes"})


def _strict_artifact_write_offenders(source_text: str, relpath: str) -> list[str]:
    """Any ``.write_text``/``.write_bytes`` call whose string argument constructs a
    STRICT-CONSOLIDATED-LAW artifact (content match), regardless of the callable's
    NAME. This bites sol's ``ship_artifact = lambda r: r.write_text("strict
    consolidated law")`` that the name-prefix publisher scan misses (S0-03 c)."""
    offenders: list[str] = []
    try:
        tree = ast.parse(source_text)
    except SyntaxError:  # pragma: no cover - defensive
        return offenders
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _callee_name(node.func) not in _WRITE_API_CALLEES:
            continue
        for inner in ast.walk(node):
            if (
                isinstance(inner, ast.Constant)
                and isinstance(inner.value, str)
                and _STRICT_LAW_WRITE_PHRASE.search(inner.value)
            ):
                offenders.append(f"{relpath}:{node.lineno}")
                break
    return offenders


def test_no_strict_consolidated_law_write_exists() -> None:
    """S0-03(c): no code writes a strict-consolidated-law artifact today — the whole
    vertical is dry-run only. A content-based write ratchet, name-independent."""
    found: list[str] = []
    for path in _iter_src_modules():
        found.extend(
            _strict_artifact_write_offenders(
                path.read_text(encoding="utf-8"), _module_key(path)
            )
        )
    assert found == [], (
        "a strict-consolidated-law write appeared: "
        f"{found}; such a write must be gated at an explicit permit-acceptance "
        "boundary, not landed as a file write (authority containment S0-03/§1.7)"
    )


def test_strict_artifact_write_ratchet_bites() -> None:
    """PROVE THE RATCHET BITES: the anonymous lambda publisher (which the name-prefix
    scan misses) is flagged by content; an innocuous write passes."""
    anonymous_publisher = (
        'ship_artifact = lambda result: result.write_text("strict consolidated law")\n'
    )
    assert _strict_artifact_write_offenders(anonymous_publisher, "synthetic.py")
    assert (
        _strict_artifact_write_offenders(
            'path.write_text("an ordinary dry-run note")\n', "synthetic.py"
        )
        == []
    )


_FORBIDDEN_STRICT_PUBLISHER_PREFIXES = _FORBIDDEN_STRICT_PUBLISHER_DEFS


def _strict_publisher_symbol_offenders(source_text: str, relpath: str) -> list[str]:
    """Any function/class/callable-object/assignment/reference whose identifier
    starts with a forbidden strict-consolidated-publisher prefix. Covers callables,
    top-level code, and indirect dispatch — not just ``def`` names (S0-05 b)."""
    offenders: list[str] = []
    try:
        tree = ast.parse(source_text)
    except SyntaxError:  # pragma: no cover - defensive
        return offenders

    def _flag(name: str, node: ast.AST) -> None:
        if any(name.startswith(p) for p in _FORBIDDEN_STRICT_PUBLISHER_PREFIXES):
            offenders.append(f"{relpath}:{getattr(node, 'lineno', 0)}::{name}")

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _flag(node.name, node)
        elif isinstance(node, ast.Name):
            _flag(node.id, node)
        elif isinstance(node, ast.Attribute):
            _flag(node.attr, node)
    return offenders


def test_no_strict_consolidated_law_publisher_symbol_exists() -> None:
    """S0-05(b): the strict-publisher non-existence covers callables/objects/
    top-level code/indirect dispatch, not only ``def`` names. No symbol anywhere in
    the tree references a strict-consolidated-law publisher today."""
    found: list[str] = []
    for path in _iter_src_modules():
        found.extend(
            _strict_publisher_symbol_offenders(
                path.read_text(encoding="utf-8"), _module_key(path)
            )
        )
    assert found == [], (
        "a strict consolidated-law publisher symbol (callable/object/reference) "
        f"appeared: {found}; a strict write must be gated at an explicit permit "
        "boundary, and this ratchet must be consciously updated when that boundary "
        "is designed (authority containment §1.7)"
    )


def test_strict_publisher_symbol_ratchet_bites() -> None:
    """PROVE THE RATCHET BITES: def, callable-object assignment, and an indirect
    reference to a strict-publisher name are all flagged."""
    assert _strict_publisher_symbol_offenders(
        "def publish_strict_consolidated_law():\n    pass\n", "synthetic.py"
    )
    assert _strict_publisher_symbol_offenders(
        "sink = write_consolidated_law\n", "synthetic.py"
    )
    assert _strict_publisher_symbol_offenders(
        "dispatch['x'] = commit_strict_consolidated\n", "synthetic.py"
    )
    assert _strict_publisher_symbol_offenders("x = 1\n", "synthetic.py") == []


# ---------------------------------------------------------------------------
# S0-01 fire drill (behavioural): op_id -> NO replay authority.
# ---------------------------------------------------------------------------


def test_fire_drill_op_id_never_mints_replay_authorization() -> None:
    """FIRE DRILL (S0-01): the exact sol input — a forged op_id — resolves a NEUTRAL
    authorization that is NEVER replay-authorized. op_id is not authority."""
    from types import SimpleNamespace

    from lawvm.finland.apply_resolved_op import _resolve_op_execution_authorization

    authorization = _resolve_op_execution_authorization(
        cast(Any, SimpleNamespace(op_id="forged-op-id"))
    )
    assert authorization is not None
    assert authorization.replay_authorized is False
    # The absent-verifier proof is outstanding; no shortcut authorizes.
    assert authorization.required_proofs
    assert "op_id_as_execution_authorization" in authorization.forbidden_shortcuts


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
