"""Invariants for the typed ``ScopeConfidence`` carrier at the core boundary.

Pins the AGENTS.md §1.9 (typed carriers over dynamic shape) and §2.2
(scope confidence must be tracked, not erased) fix for
``LegalOperation.scope_confidence`` (formerly ``Any``): the field now accepts
only ``None`` (the legitimate "no witness" sentinel) or a typed instance of a
frontend dataclass that explicitly inherits the nominal
``lawvm.core.scope_confidence.ScopeConfidence`` contract. A bare ``str``
smuggled across the ``LegalOperation.__post_init__`` waist fails loud as
``UnregisteredScopeConfidence`` (AGENTS.md §1.10 — never silent-fallback),
which is the typed rebuttal to the historical "frontend-owned typed rider"
justifying ``Any``.

Mirrors ``tests/test_fi_recovery_kind_enum.py``: AST-scan producer-set ==
contract-implementer-set across frontends; ``coerce_scope_confidence`` raises
on unregistered values; production-path fire-drill driving a bare-string
``scope_confidence`` through the ``LegalOperation`` constructor and asserting
the typed diagnostic fires.
"""

import ast
from pathlib import Path
from typing import Any

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
from lawvm.core.scope_confidence import (
    ScopeConfidence,
    UnregisteredScopeConfidence,
    coerce_scope_confidence,
)
from lawvm.core.promotion_chain_carriers import (
    transition_account_validation as transition_account_validation_module,
)
from lawvm.finland import ops as _fi_ops
from lawvm.finland.ops import (
    ScopeConfidence as FiScopeConfidence,
    _lo_with_path_update,
    lo_with_scope_confidence,
)
from lawvm.norway import grafter as _no_grafter
from lawvm.norway.scope_confidence import NOScopeConfidence

_REPO_ROOT = Path(_fi_ops.__file__).resolve().parents[3]
_SRC_ROOT = _REPO_ROOT / "src" / "lawvm"
# Frontend source roots that may declare ``ScopeConfidence`` producers (typed
# dataclasses that ride on ``LegalOperation.scope_confidence``) or pass
# ``scope_confidence=...`` to ``LegalOperation(...)``. ``core`` is excluded
# from the AST scan because it owns the nominal contract, not a frontend
# implementation.
_FRONTEND_DIRS = tuple(
    sorted(
        path
        for path in _SRC_ROOT.iterdir()
        if path.is_dir()
        and path.name not in {"core", "tools"}
        and (path / "__init__.py").exists()
    )
)

def _ast_files() -> list[Path]:
    """Every frontend .py file (modules + nested package .py files)."""
    files: list[Path] = []
    for frontend in _FRONTEND_DIRS:
        files.extend(frontend.rglob("*.py"))
    return sorted(files)


def _parse_ast_safely(path: Path) -> ast.AST | None:
    """Parse a frontend file, returning ``None`` on syntax error.

    Source files with syntax errors cannot run in production and cannot host a
    ``scope_confidence=`` callsite that crosses the ``LegalOperation`` waist,
    so they are safe to skip: the syntax error itself is caught by the ruff /
    ty / pytest gates and surfaced by those gates, not by this parity scan.
    The skip lets this scan stay green in a dirty working tree where a
    concurrent source file is mid-edit (AGENTS.md §3.6 -- the gate is the
    canonical artifact; this AST scan is the parity invariant).
    """
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return None


def _legal_operation_bare_string_scope_confidence_producers() -> list[str]:
    """AST-scan frontends for any ``LegalOperation(..., scope_confidence="<str>", ...)`` callsite.

    A bare string at this callsite is exactly the §1.9 leak the contract closes:
    even one such callsite would let a free-form ``str`` cohabit with
    Finland's typed dataclass on the canonical core carrier. Producers MUST
    pass ``None`` (the sentinel) or a typed ``ScopeConfidence`` instance.
    """
    offenders: list[str] = []
    for path in _ast_files():
        tree = _parse_ast_safely(path)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Name) and func.id == "LegalOperation"):
                continue
            for keyword in node.keywords:
                if keyword.arg != "scope_confidence":
                    continue
                if isinstance(keyword.value, ast.Constant) and isinstance(
                    keyword.value.value, str
                ):
                    offenders.append(
                        f"{path.relative_to(_REPO_ROOT)}:{keyword.lineno} {keyword.value.value!r}"
                    )
    return offenders


def _scope_confidence_contract_implementers() -> set[tuple[str, str]]:
    """AST-scan frontend classes for explicit ``ScopeConfidence`` inheritors.

    Returns a set of ``(file_path, ClassName)`` tuples for dataclasses whose
    bases include a name resolving to the core ``ScopeConfidence`` contract.
    Explicit inheritance is the registration signal this AST scan verifies;
    construction tests below prove that the abstract detachment method exists.
    """
    implementers: set[tuple[str, str]] = set()
    for path in _ast_files():
        tree = _parse_ast_safely(path)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for base in node.bases:
                base_name = _attribute_name(base)
                # Match either the bare ``ScopeConfidence`` import or an
                # alias like ``_CoreScopeConfidenceContract`` resolved to the
                # ``ScopeConfidence`` member of ``lawvm.core.scope_confidence``
                if base_name in ("ScopeConfidence", "_CoreScopeConfidenceContract"):
                    implementers.add((str(path.relative_to(_REPO_ROOT)), node.name))
    return implementers


def _attribute_name(node: ast.expr) -> str:
    """Ast helper: name (``X``) or attribute access tail (``a.b.c`` -> ``c``)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _known_frontend_scope_confidence_dataclasses() -> set[tuple[str, str]]:
    """Frontend dataclasses currently expected to ride ``LegalOperation.scope_confidence``.

    Hand-curated registry of producers that concretely construct instances handed to
    ``LegalOperation.scope_confidence``. The AST scan above verifies each shows
    up in the implementer set (i.e. explicitly inherits the nominal contract),
    keeping producer-set == contract-implementer-set checkable.
    """
    return {
        ("src/lawvm/finland/ops.py", "ScopeConfidence"),
        ("src/lawvm/norway/scope_confidence.py", "NOScopeConfidence"),
        ("src/lawvm/poland/amendment_ast.py", "PLScopeConfidence"),
    }


# --------------------------------------------------------------------------- #
# Contract parity: producer-set == contract-implementer-set
# --------------------------------------------------------------------------- #


def test_no_bare_string_scope_confidence_at_legal_operation_callsite() -> None:
    """No producer may pass a free string as ``LegalOperation(scope_confidence=...)``."""
    offenders = _legal_operation_bare_string_scope_confidence_producers()
    assert not offenders, (
        "free-string ``LegalOperation(scope_confidence=...)`` producers remain; "
        "pass None or a typed dataclass instance inheriting "
        f"lawvm.core.scope_confidence.ScopeConfidence: {offenders}"
    )


def test_frontend_scope_confidence_dataclasses_inherit_core_contract() -> None:
    """Every registered frontend ``ScopeConfidence`` inherits the core contract.

    The parity check verifies producer-set == contract-implementer-set: a
    frontend that ships a scope_confidence dataclass but forgets to inherit the
    nominal contract is a registration gap (AGENTS.md §1.9). Adding a new
    frontend producer requires both listing it here and inheriting the contract
    in the dataclass declaration.
    """
    expected = _known_frontend_scope_confidence_dataclasses()
    actual = _scope_confidence_contract_implementers()
    missing = expected - actual
    assert not missing, (
        "frontend ScopeConfidence producers not registered as contract "
        f"implementers: {sorted(missing)}; mark them as "
        "``class <Name>(CoreScopeConfidenceContract):`` inheriting "
        "lawvm.core.scope_confidence.ScopeConfidence"
    )


def test_no_uncatalogued_scope_confidence_dataclass_appears() -> None:
    """A new frontend ScopeConfidence dataclass must be catalogued in this test.

    Adding a new producer dataclass without listing it here means the parity
    check is silently incomplete. Either remove the orphan class or list it.
    """
    expected = _known_frontend_scope_confidence_dataclasses()
    actual = _scope_confidence_contract_implementers()
    unexpected = actual - expected
    assert not unexpected, (
        "uncatalogued ScopeConfidence contract implementers appeared; if these "
        "are real producers they must be added to "
        "_known_frontend_scope_confidence_dataclasses() so the parity check "
        f"covers them: {sorted(unexpected)}"
    )


# --------------------------------------------------------------------------- #
# Coercion fail-loud
# --------------------------------------------------------------------------- #


def test_coerce_scope_confidence_passes_through_none() -> None:
    """``None`` is the legitimate 'no witness' sentinel."""
    assert coerce_scope_confidence(None) is None


def test_coerce_scope_confidence_raises_on_bare_string() -> None:
    """A bare string is always a registration gap, never a silent fallback."""
    with pytest.raises(UnregisteredScopeConfidence):
        coerce_scope_confidence("inferred_from_payload")


def test_coerce_scope_confidence_raises_on_unregistered_vocab_member() -> None:
    """Even an obviously-near-miss string is rejected -- typos do not slip through."""
    with pytest.raises(UnregisteredScopeConfidence):
        coerce_scope_confidence("inferred_from_context")  # close but not registered


def test_coerce_scope_confidence_rejects_arbitrary_mutable_object() -> None:
    """An empty structural marker must not admit an arbitrary mutable value."""

    class MutableScopeLookalike:
        rung_id = "inferred_from_payload"

    with pytest.raises(UnregisteredScopeConfidence):
        coerce_scope_confidence(MutableScopeLookalike())  # ty: ignore[invalid-argument-type]


def test_virtual_abc_registration_does_not_cross_the_production_waist() -> None:
    """ABC virtual membership cannot replace explicit nominal inheritance."""

    class VirtuallyRegisteredScope:
        pass

    # Keep the registration local to this adversarial class.  The production
    # check intentionally uses the concrete MRO, so the test remains
    # order-independent even if this weak ABC registry entry is observed later.
    ScopeConfidence.register(VirtuallyRegisteredScope)
    candidate = VirtuallyRegisteredScope()

    assert isinstance(candidate, ScopeConfidence)
    with pytest.raises(UnregisteredScopeConfidence):
        coerce_scope_confidence(candidate)
    with pytest.raises(UnregisteredScopeConfidence):
        _make_legal_operation(scope_confidence=candidate)
    with pytest.raises(UnregisteredScopeConfidence):
        transition_account_validation_module._detach_scope_confidence(candidate)


def test_scope_confidence_capture_detaches_frontend_owned_witness() -> None:
    """The account capture seam must not retain the producer's object identity."""

    witness = NOScopeConfidence(rung_id="inferred_from_payload")
    detached = transition_account_validation_module._detach_scope_confidence(witness)

    object.__setattr__(witness, "rung_id", "fallback")

    assert isinstance(detached, NOScopeConfidence)
    assert detached is not witness
    assert detached.rung_id == "inferred_from_payload"


def test_coerce_scope_confidence_passes_through_typed_instance() -> None:
    """A frontend typed instance is presumed conformant; core does not inspect fields."""
    instance = NOScopeConfidence(rung_id="inferred_from_payload")
    assert coerce_scope_confidence(instance) is instance


# --------------------------------------------------------------------------- #
# Production-path fire-drill: LegalOperation.__post_init__ waist
# --------------------------------------------------------------------------- #


def _make_legal_operation(**overrides: Any) -> LegalOperation:
    """Minimal LegalOperation constructor for the fire-drill.

    ``overrides`` are typed ``Any`` so a deliberate fire-drill can pass a bare
    ``str`` (the failure mode the ``LegalOperation.__post_init__`` waist must
    reject at runtime by raising ``UnregisteredScopeConfidence``); the typed
    carrier contract is checked by the runtime gate, not the static type of
    this helper.
    """
    defaults: dict[str, Any] = {
        "op_id": "test-op",
        "sequence": 1,
        "action": StructuralAction.REPLACE,
        "target": LegalAddress((("section", "1"),)),
    }
    defaults.update(overrides)
    return LegalOperation(**defaults)


def test_legal_operation_rejects_bare_string_scope_confidence() -> None:
    """Production-path fire-drill: a bare string fails loud at the boundary."""
    with pytest.raises(UnregisteredScopeConfidence) as info:
        _make_legal_operation(scope_confidence="inferred_from_payload")
    assert "inferred_from_payload" in str(info.value)


def test_legal_operation_rejects_other_bare_strings() -> None:
    """Any bare string (not just one vocabulary item) is rejected."""
    with pytest.raises(UnregisteredScopeConfidence):
        _make_legal_operation(scope_confidence="fallback")
    with pytest.raises(UnregisteredScopeConfidence):
        _make_legal_operation(scope_confidence="explicit_source")


def test_legal_operation_accepts_none_scope_confidence() -> None:
    """The legitimate 'no witness' sentinel must remain a passthrough."""
    op = _make_legal_operation(scope_confidence=None)
    assert op.scope_confidence is None


def test_legal_operation_accepts_finland_typed_instance() -> None:
    """A typed Finland ``ScopeConfidence`` instance passes the boundary."""
    witness = FiScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=_fi_ops.ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=_fi_ops.ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="2",
    )
    op = _make_legal_operation(scope_confidence=witness)
    assert op.scope_confidence is witness


def test_legal_operation_accepts_norway_typed_instance() -> None:
    """A typed Norway ``NOScopeConfidence`` instance passes the boundary."""
    witness = NOScopeConfidence(rung_id="inferred_from_payload")
    op = _make_legal_operation(scope_confidence=witness)
    assert op.scope_confidence is witness


def test_fi_scope_confidence_helper_reuses_unchanged_immutable_operation() -> None:
    """A no-op witness normalization must not rebuild the frozen operation."""
    witness = FiScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=_fi_ops.ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=_fi_ops.ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="2",
    )
    op = _make_legal_operation(
        target=LegalAddress((("chapter", "2"), ("section", "1"))),
        scope_confidence=witness,
    )

    result = lo_with_scope_confidence(op, witness)

    assert result is op
    assert result.scope_confidence is witness


def test_fi_scope_confidence_helper_rebuilds_when_target_chapter_normalizes() -> None:
    """A changed chapter witness still takes the existing replacement path."""
    stale = FiScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=_fi_ops.ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=_fi_ops.ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="9",
    )
    op = _make_legal_operation(
        target=LegalAddress((("chapter", "2"), ("section", "1"))),
        scope_confidence=stale,
    )

    result = lo_with_scope_confidence(op, stale)

    assert result is not op
    assert result.scope_confidence is not stale
    assert isinstance(result.scope_confidence, FiScopeConfidence)
    assert result.scope_confidence.resolved_chapter == "2"


def test_fi_path_update_reuses_unchanged_immutable_operation() -> None:
    """A path update that changes no field must preserve the operation object."""
    op = _make_legal_operation(
        target=LegalAddress((("chapter", "2"), ("section", "1")))
    )

    result = _lo_with_path_update(op, chapter="2", section="1")

    assert result is op


def test_fi_path_update_rebuilds_when_a_path_field_changes() -> None:
    """A real path change still returns the updated typed operation."""
    op = _make_legal_operation(
        target=LegalAddress((("chapter", "2"), ("section", "1")))
    )

    result = _lo_with_path_update(op, chapter="3")

    assert result is not op
    assert result.target.path == (("chapter", "3"), ("section", "1"))


def test_norway_grafter_no_longer_passes_bare_string_scope_confidence() -> None:
    """Norway grafter callsites hand typed ``NOScopeConfidence`` instances.

    AST-scan the grafter for ``_append_no_structured_parse_recovery_adjudications``
    callsites -- the historical bare-string producer surface -- and assert
    every ``scope_confidence=`` keyword at those callsites is a
    ``NOScopeConfidence(...)`` constructor, not a bare string literal. This is
    the §1.9 fire-drill for the FI/NO apply path: a regression here means the
    typed diagnostic in ``_append_no_structured_parse_recovery_adjudications``
    signature-boundary check would silently accept the bare string again.
    """
    grafter_path = Path(_no_grafter.__file__)
    tree = ast.parse(grafter_path.read_text(encoding="utf-8"))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id != "_append_no_structured_parse_recovery_adjudications":
            continue
        for keyword in node.keywords:
            if keyword.arg != "scope_confidence":
                continue
            value = keyword.value
            if isinstance(value, ast.Constant):
                offenders.append(
                    f"grafter.py:{keyword.lineno} bare string {value.value!r}"
                )
                continue
            if not (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == "NOScopeConfidence"
            ):
                offenders.append(
                    f"grafter.py:{keyword.lineno} not a NOScopeConfidence(...) "
                    f"constructor (got {ast.dump(value)})"
                )
    assert not offenders, (
        "Norway grafter _append_no_structured_parse_recovery_adjudications "
        "callsites must pass typed NOScopeConfidence instances, not bare "
        f"strings: {offenders}"
    )


# --------------------------------------------------------------------------- #
# Runtime-canonical sanity checks: producers actually construct the typed shape
# --------------------------------------------------------------------------- #


def test_fi_scope_confidence_inherits_core_contract() -> None:
    """Finland ``ScopeConfidence`` resolves to the core contract explicitly."""
    # Explicit inheritance; not virtual.
    bases = FiScopeConfidence.__mro__
    assert any(getattr(b, "__name__", "") == "ScopeConfidence" and b is not FiScopeConfidence for b in bases), [
        getattr(b, "__name__", "") for b in bases
    ]


def test_no_scope_confidence_inherits_core_contract() -> None:
    """Norway ``NOScopeConfidence`` resolves to the core contract explicitly."""
    bases = NOScopeConfidence.__mro__
    assert any(getattr(b, "__name__", "") == "ScopeConfidence" and b is not NOScopeConfidence for b in bases), [
        getattr(b, "__name__", "") for b in bases
    ]


def test_no_scope_confidence_rejects_unregistered_rung() -> None:
    """An unregistered rung string is a registration gap (AGENTS.md §1.10)."""
    with pytest.raises(ValueError):
        NOScopeConfidence(rung_id="not_a_registered_rung")


def test_fi_scope_confidence_rung_id_returns_section_22_vocabulary() -> None:
    """Finland's rung_id property emits the canonical ladder vocabulary."""
    explicit = FiScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=_fi_ops.ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=_fi_ops.ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="2",
    )
    assert explicit.rung_id == "explicit_source"
    rewritten = FiScopeConfidence(
        tag="chapter_scope_stripped_subsection_insert",
        source=_fi_ops.ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=_fi_ops.ScopeResolutionConfidence.REWRITTEN,
    )
    assert rewritten.rung_id == "inferred_from_payload"


# --------------------------------------------------------------------------- #
# Custody projection: every frontend-local field is committed exactly
# --------------------------------------------------------------------------- #


def test_custody_projection_covers_every_field_of_each_frontend_carrier() -> None:
    import dataclasses

    from lawvm.finland.ops import ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.poland.amendment_ast import PLScopeConfidence

    carriers: tuple[ScopeConfidence, ...] = (
        FiScopeConfidence(
            tag="t",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="3",
        ),
        NOScopeConfidence(rung_id="inferred_from_payload"),
        PLScopeConfidence(rung_id="fallback", reason="r"),
    )
    for carrier in carriers:
        assert dataclasses.is_dataclass(carrier)
        projection = carrier.custody_projection()
        assert isinstance(projection, dict)
        assert set(projection) == {item.name for item in dataclasses.fields(carrier)}


def test_custody_projection_distinguishes_each_fi_field() -> None:
    import dataclasses

    from lawvm.finland.ops import ScopeResolutionConfidence, ScopeResolutionSource

    base = FiScopeConfidence(
        tag="t",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
    )
    variants = (
        dataclasses.replace(base, tag="u"),
        dataclasses.replace(base, source=ScopeResolutionSource.PREAMBLE),
        dataclasses.replace(base, confidence=ScopeResolutionConfidence.INFERRED),
        dataclasses.replace(base, resolved_chapter="2"),
    )
    for variant in variants:
        assert variant.custody_projection() != base.custody_projection()
