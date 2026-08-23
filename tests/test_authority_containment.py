"""Authority-containment ratchets (S0, Pro 2026-07-17 §1).

REVERSIBLE-NOW containment. It hardens the existing forge-able / backwards authority
surfaces against authorizing a future strict consolidated-law write, without changing
FI replay/reconstruction behaviour.

The binding invariant: mutation permission is evaluated only at an exact-subject,
exact-state phase-local admission boundary; ``effect_execution_authorization`` defaults
false; a landed write NEVER mints authority; the legacy minter stays terminally
``VERIFIER_ABSENT``.

WHAT IS LOAD-BEARING vs BEST-EFFORT (honest scope, P5-S0-02/03). The guarantee that no
op mints replay authority does NOT rest on total AST coverage. It rests on two
behavioural/structural facts about the LIVE gate: (i) ``_gate_execution_authorization_
at_op`` has NO ACCEPTING BRANCH — it consumes NOTHING as authority and unconditionally
strict-blocks every state-mutating op (pinned by the exact-true-carrier BEHAVIORAL test
``test_gate_behaviorally_strict_blocks_even_an_exact_true_carrier`` that drives the real
gate, and by the byte-stable no-accepting-``return`` + unconditional-block AST shape);
and (ii) the neutral per-op authorization is constructed with the literal
``effect_execution_authorization=False``. The AST/substring/data-flow scans below are BEST-EFFORT
STRUCTURAL TRIPWIRES for KNOWN authority-reintroduction SHAPES (a reintroduced
``effect_execution_authorization=True``, a named constructor alias, a ledger-drop idiom, a
strict-publisher symbol, a strict-law write). They are NOT total and do NOT prove no
reintroduction is possible. Explicitly OUT of their scope — acknowledged best-effort
gaps mitigated by the live gate — are: arbitrary data flow / value aliasing; attribute
or subscript rebind chains (``ns.EA = ...`` / ``d["EA"] = ...``); dynamic dispatch
(``getattr``/``globals()``/imported callables); and a fully dynamic or imported payload
written through a neutrally-named sink. Adding a real authority boundary must update
these ratchets AND pass a fresh adversarial review — the tripwires reduce the chance of
a SILENT slip, they do not certify impossibility.

These tests pin (Pro §1's seven points):

1. ``ExecutionPermit`` / ``PermitStatus`` are NOT in the package public ``__all__``.
2. ``LegacyExecutionPermitV1`` is loadable but permanently non-authorizing.
3. Future strict code can reject the legacy schema exactly.
4. The FI apply outcome is ``ApplyOutcomeConsistency`` EVIDENCE (no authority
   conclusion, ``authorizes_mutation`` hard False, no ``effect_execution_authorization``).
5. An empty write set is ``NO_WRITE_OBSERVED`` (a valid no-op needs an
   independently authorized ``AuthorizedNoOpDisposition``, which cannot authorize).
6. ``mint_execution_permit`` is terminally ``VERIFIER_ABSENT`` (no mint path).
7. Negative reachability (best-effort): no ENUMERATED strict-consolidated-law
   publisher SYMBOL (name-prefix set) and no ENUMERATED write sink passing a
   strict-consolidated-law string CONSTANT (direct or one-assignment-indirected)
   exists, and no NON-ALLOWLISTED module CALLS the legacy-carrier rejection helper
   or constructs a legacy execution permit (a no-CALL-SITE check — the carrier package
   IS eagerly re-exported/imported, so this is NOT an import-unreachability proof). A
   NEUTRALLY-NAMED sink writing a FULLY-DYNAMIC or IMPORTED payload is out of scope
   (a mitigated residual, not closed by these scans).
"""

import ast
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, cast

import pytest

import lawvm.core.promotion_chain_carriers as pcc
import lawvm.core.promotion_chain as promotion_chain_facade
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
_REPO_ROOT = _SRC_ROOT.parent.parent

def _src(module_relpath: str) -> str:
    return (_SRC_ROOT / module_relpath).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Point 1 — the mutation-authorizing names are gone from the public surface
# ---------------------------------------------------------------------------


def test_execution_permit_and_permit_status_not_public() -> None:
    assert "ExecutionPermit" not in pcc.__all__
    assert "PermitStatus" not in pcc.__all__
    assert "ExecutionPermit" not in promotion_chain_facade.__all__
    assert "PermitStatus" not in promotion_chain_facade.__all__
    # The legacy replacement IS exported (loadable), and so is the rejection helper.
    assert "LegacyExecutionPermitV1" in pcc.__all__
    assert "reject_legacy_execution_permit" in pcc.__all__
    # The old public names are not even importable attributes of the package.
    assert not hasattr(pcc, "ExecutionPermit")
    assert not hasattr(pcc, "PermitStatus")


def test_current_normative_authority_vocabulary_is_non_granting() -> None:
    """Current contracts must not regress to the superseded portable-permit design."""

    paths = (
        "AGENTS.md",
        "notes/LAWVM_PIPELINE_CONTRACT.md",
        "notes/LAWVM_CONSTITUTION.md",
        "notes/PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md",
        "notes/LAWVM_PROOF_SURFACES.md",
        "notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md",
        "notes/PUBLIC_SCHEMA_PLANE_REGISTRY.md",
        "notes/SPEC_INDEX.md",
        "notes/LAWVM_ARCHITECTURE_INDEX.md",
        "notes/FRONTEND_MATURITY_BY_WAIST.md",
        "notes/CERTIFICATE_SCHEMA_V0.md",
        "notes/DIFFICULT_QUESTIONS_EXECUTION.md",
        "notes/ARCHITECTURE_LEAK_LEDGER.md",
        "jurisdiction_starter/README.md",
    )
    documents = {
        path: (_REPO_ROOT / path).read_text(encoding="utf-8")
        for path in paths
    }
    combined = "\n".join(documents.values())
    forbidden = (
        "Replay authorization is conferred ONLY by an `ExecutionAuthorization`",
        "only an explicit `ExecutionAuthorization` (or satisfied replay gate) may confer",
        "# Promotion-chain authorization subject and final replay permit",
        "-> ExecutionPermit\n  -> Replay",
        "This is the only pre-replay object with mutation authority.",
        "ExecutionAuthorization allowed mutation region",
        "`ExecutionAuthorization` is the waist between",
        "SourceWitness -> Claim/Assertion -> ExecutionAuthorization",
        "promotion dossier + `ExecutionPermit`",
        "final dossier-bound `ExecutionPermit`",
        "Keep the two-flag promotion + forbidden_shortcuts as the canonical authority waist.",
        "**CHECKED** —",
        "NO certificate checker exists",
    )

    assert all(fragment not in combined for fragment in forbidden)
    assert "ExecutionAuthorization` is a non-granting" in combined
    assert "exact-subject, exact-state phase-local admission" in combined
    assert "No current serialized object is a mutation capability." in (
        documents["notes/PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md"]
    )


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


def test_reject_legacy_permit_rejects_list_envelope() -> None:
    """P3-S0-04 bite: a legacy shape hidden THROUGH a decoded-JSON LIST envelope is
    recursively rejected — the recursion traverses exact ``list`` containers, not only
    exact ``dict`` values. sol's concrete input: ``{"payload": [{"schema": legacy}]}``."""
    # sol's exact reproduced input.
    list_nested = {"payload": [{"schema": LEGACY_EXECUTION_PERMIT_SCHEMA}]}
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(list_nested)
    # A legacy capability field hidden inside a list is likewise caught.
    list_capability = {"items": [{"a": 1}, {"permit_status": "valid"}]}
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(list_capability)
    # Deeply nested through mixed dict/list envelopes.
    deep_mixed = {"a": [{"b": [{"schema": LEGACY_EXECUTION_PERMIT_SCHEMA}]}]}
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(deep_mixed)
    # A TOP-LEVEL list envelope is also traversed.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit([{"schema": LEGACY_EXECUTION_PERMIT_SCHEMA}])
    # An unrelated list of scalars / unrelated dicts passes through untouched.
    reject_legacy_execution_permit({"payload": ["a", 1, {"schema": "lawvm.other.v1"}]})
    reject_legacy_execution_permit([{"schema": "lawvm.other.v1"}, "note"])


def test_reject_legacy_permit_fails_closed_on_nested_non_list_sequence() -> None:
    """P3-S0-04 bite: a nested NON-exact-``list`` Sequence (a tuple, whose iteration
    could hide the legacy shape) is rejected FAIL-CLOSED — only exact decoded-JSON
    containers (exact dict / exact list) are traversed; any other container is refused."""
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit({"payload": ({"schema": LEGACY_EXECUTION_PERMIT_SCHEMA},)})
    # Even a benign-looking tuple of scalars is refused (untrusted container shape).
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit({"payload": ("a", "b")})


def test_reject_legacy_permit_fails_closed_on_top_level_non_exact_container() -> None:
    """P4-S0-02 bite: at the TOP LEVEL, only an exact ``dict`` and an exact ``list`` are
    trusted decoded-JSON containers. ANY OTHER top-level container — a ``list`` SUBCLASS,
    a ``tuple``, or a ``set`` — is rejected FAIL-CLOSED (its overridable iteration/access
    may hide the legacy shape). sol's reproduced inputs all returned normally pre-fix."""

    class _HostileList(list):  # a list SUBCLASS is NOT an exact list
        pass

    # sol input #1: a list-subclass envelope carrying the legacy shape.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(_HostileList([{"schema": LEGACY_EXECUTION_PERMIT_SCHEMA}]))
    # Even a benign list-subclass is refused (untrusted container shape, fail-closed).
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(_HostileList(["harmless"]))
    # sol input #2: a top-level TUPLE envelope.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, ({"schema": LEGACY_EXECUTION_PERMIT_SCHEMA},)))
    # sol input #3: a top-level SET envelope (frozenset of hashable scalars).
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, frozenset({"permit_status"})))
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"a", "b"}))
    # An EXACT benign list-of-scalars still passes (regression: exact-list arm intact).
    reject_legacy_execution_permit(["a", 1, {"schema": "lawvm.other.v1"}])
    # A top-level scalar leaf (str / int) carries no shape and passes through.
    reject_legacy_execution_permit(cast(Any, "an unrelated string"))
    reject_legacy_execution_permit(cast(Any, 42))


def test_reject_legacy_permit_rejects_nested_typed_permit_instance() -> None:
    """P4-S0-02: a ``LegacyExecutionPermitV1`` instance nested as a value inside a
    decoded container is rejected (out-of-decoded-JSON-contract defense-in-depth — a
    typed permit is neither dict/list nor str/Mapping/Sequence/Set, so without the
    explicit guard it would fall through and PASS)."""
    permit = object.__new__(LegacyExecutionPermitV1)
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit({"payload": permit})
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit([permit])


def test_reject_legacy_permit_whitelist_total_rejects_non_container_objects() -> None:
    """P5-S0-01 bite: the rejection helper is a WHITELIST — it traverses exact ``dict`` /
    exact ``list``, PASSES an exact-typed scalar leaf, and REJECTS every OTHER object
    FAIL-CLOSED at BOTH the top level and nested. sol's four reproductions — a
    ``dict_values`` view and a generator, each top-level and nested, all returned
    NORMALLY pre-fix (fell through the ``str``/``Sequence``/``Set`` blacklist) while
    carrying the legacy shape; each now rejects, as do an iterator, a ``dict_keys`` view,
    and even a BENIGN non-whitelisted container (the whitelist is fail-closed on the
    container SHAPE, not its content)."""
    legacy = {"schema": LEGACY_EXECUTION_PERMIT_SCHEMA}
    # sol reproduction #1: a TOP-LEVEL dict_values view carrying the legacy shape.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"x": legacy}.values()))
    # sol reproduction #2: a NESTED dict_values view.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"payload": {"x": legacy}.values()}))
    # sol reproduction #3: a TOP-LEVEL generator yielding the legacy shape.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, (x for x in [legacy])))
    # sol reproduction #4: a NESTED generator.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"payload": (x for x in [legacy])}))
    # An iterator and a dict_keys view (generic Collections) are likewise refused.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, iter([legacy])))
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"payload": iter([legacy])}))
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"a": 1}.keys()))
    # A BENIGN non-whitelisted container (hides no legacy shape) is still refused —
    # fail-closed on the container SHAPE, top-level and nested.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, (x for x in ["harmless"])))
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"payload": {"h": 1}.values()}))


def test_reject_legacy_permit_whitelist_passes_exact_scalars_and_containers() -> None:
    """P5-S0-01 regression: the whitelist still PASSES the legitimate decoded-JSON
    shapes — exact ``dict`` / exact ``list`` containers and exact-typed scalar leaves
    (``str``/``bytes``/``bytearray``/``int``/``float``/``bool``/``None``) at the top
    level and nested — untouched."""
    for scalar in ("text", b"bytes", bytearray(b"ba"), 42, 3.14, True, False, None):
        reject_legacy_execution_permit(cast(Any, scalar))
    reject_legacy_execution_permit({})
    reject_legacy_execution_permit(cast(Any, ["a", 1, 3.14, True, None, b"x"]))
    reject_legacy_execution_permit(
        {"a": "text", "b": 1, "c": [None, True, 2.0], "d": {"e": b"x"}}
    )


class _HashableHostileMappingKey(Mapping[str, object]):
    """A HASHABLE hostile ``Mapping`` usable as a dict KEY.

    It exposes the legacy schema through ``__getitem__`` / membership while iterating
    EMPTY — so a values-only or ``dict(...)``-snapshot traversal never observes it, yet
    ``candidate[<this key>]`` (or a lookup keyed on it) would yield the legacy schema.
    Being a non-``str`` key, the P6-S0-01 key gate must refuse it fail-closed before it
    can matter.
    """

    def __getitem__(self, key: object) -> object:
        return LEGACY_EXECUTION_PERMIT_SCHEMA

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0

    def __contains__(self, key: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 0


def test_reject_legacy_permit_rejects_non_str_dict_keys() -> None:
    """P6-S0-01 bite: an exact dict's KEYS are objects too, and the whitelist traversal
    formerly read only ``snapshot.values()`` — so a non-``str`` key could smuggle a legacy
    shape past it (``{("tuple","key"): "safe"}`` and an exact dict whose KEY is a hashable
    hostile ``Mapping`` exposing the legacy schema both returned NORMALLY pre-fix). The key
    gate now requires EVERY key to be an EXACT ``str`` at the top level AND every nesting
    depth, refusing every other key type fail-closed. Benign exact-str-keyed dicts pass."""
    hostile_key = _HashableHostileMappingKey()
    # Top-level: a TUPLE key is refused.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {("tuple", "key"): "safe"}))
    # Top-level: a hashable hostile-Mapping key exposing the legacy schema is refused.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {hostile_key: "safe"}))
    # NESTED (inside an exact-dict value): a non-str key one level down is refused.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"payload": {("tuple", "key"): "safe"}}))
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {"payload": {hostile_key: "safe"}}))
    # NESTED inside a LIST envelope: a non-str key is refused via the list recursion.
    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, [{(1, 2): "safe"}]))
    # A str SUBCLASS key is likewise refused (exact-type gate, not isinstance).
    class _StrSub(str):
        pass

    with pytest.raises(LegacyExecutionPermitRejected):
        reject_legacy_execution_permit(cast(Any, {_StrSub("k"): "safe"}))
    # Benign exact-str-keyed dicts (top-level and nested) still PASS untouched.
    reject_legacy_execution_permit({"a": "text", "nested": {"b": 1, "c": [None, True]}})
    reject_legacy_execution_permit({"schema": "lawvm.other.v1", "k": {"deep": "ok"}})


# ---------------------------------------------------------------------------
# Point 4/5 — the FI apply outcome is EVIDENCE, never authority
# ---------------------------------------------------------------------------


def test_apply_outcome_consistency_is_non_authorizing() -> None:
    evidence = ApplyOutcomeConsistency(
        write_observed=True, boundaries_respected=True, no_blocking_apply_finding=True
    )
    assert evidence.authorizes_mutation is False
    # No authority field survives on the evidence object or its committed row.
    assert not hasattr(evidence, "effect_execution_authorization")
    assert "effect_execution_authorization" not in evidence.to_row()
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

# Modules that legitimately DEFINE / re-export the legacy carrier package. This
# allowlist scopes the no-CALL-SITE check: no OTHER module may CALL the rejection
# helper or construct a legacy permit. The package IS eagerly re-exported/imported,
# so this is NOT an import-graph unreachability fence.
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


def test_no_call_site_of_legacy_permit_helper_or_execution_permit_construction() -> None:
    """P6-S0-02 — a repository-wide NO-CALL-SITE fence (NOT an import-graph unreachability
    proof). This is a SUBSTRING scan, not import analysis. It asserts a real, checkable
    property: no production module OUTSIDE the carrier-package allowlist (a) CALLS
    ``reject_legacy_execution_permit(...)``, (b) CONSTRUCTS an ``ExecutionPermit(...)``, or
    (c) even NAMES the legacy carrier type ``LegacyExecutionPermitV1``.

    HONEST SCOPE (why this is NOT an unreachability proof). The carrier package is
    eagerly imported by its own ``__init__``. What this test establishes is narrower
    and true: no production module outside the carrier package invokes
    the rejection helper,
    constructs a permit, or references the legacy carrier TYPE by name. It does NOT prove
    the carrier is unreachable "from any code that could publish"; that guarantee rests
    elsewhere — the live gate's no-accepting-branch structure and the behavioral
    exact-true-carrier test (authority containment §1.7)."""
    offenders: list[str] = []
    for path in _iter_src_modules():
        key = _module_key(path)
        if key in _CARRIER_PACKAGE_ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        if (
            "reject_legacy_execution_permit(" in text
            or "ExecutionPermit(" in text
            or "LegacyExecutionPermitV1" in text
        ):
            offenders.append(key)
    assert offenders == [], (
        "a production module outside the carrier allowlist calls the legacy-permit "
        "rejection helper, constructs an ExecutionPermit, or names the legacy carrier "
        f"type: {offenders}. This is a NO-CALL-SITE fence over the legacy authority "
        "carrier, not an import-graph unreachability proof (authority containment §1.7)"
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
# here (and routing it through an exact-subject/state admission boundary), not a silent slip.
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
    """Negative existence (scoped): no function DEFINITION whose name starts with an
    ENUMERATED strict-consolidated-law publisher prefix exists in the tree today. This
    proves the enumerated def-name shapes are absent — it does NOT prove that no
    dynamically-named or imported publisher exists (that neutral/dynamic surface is out
    of this scan's scope; the symbol-reference and write-sink ratchets plus the
    legacy-carrier no-CALL-SITE check MITIGATE but do not close it). A landed write can never
    mint authority, so the whole vertical is dry-run only today."""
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
        f"{found}; such a write must be gated at an exact-subject/state phase-local "
        "admission boundary (not landed-result authority), and this ratchet must be "
        "consciously updated when that boundary is designed (authority containment §1.7)"
    )


# ---------------------------------------------------------------------------
# S0-05 — AST/data-flow ratchets that BITE (non-substring, callable/object/
# top-level/indirect coverage), plus the S0-01/S0-02 fire drills.
# ---------------------------------------------------------------------------

# The FI apply/replay/certificate AUTHORITY-CONTAINMENT WAIST. Inside these modules
# the ONLY acceptable ``effect_execution_authorization`` value for an ``ExecutionAuthorization``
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


def _value_aliases_canonical(value: ast.expr, locals_: set[str]) -> bool:
    """True iff ``value`` binds the canonical constructor/factory to a new name.

    A direct rebind (``EA = ExecutionAuthorization``) OR a callable-factory
    (``partial``/wrapper) that takes a canonical name as a POSITIONAL argument
    (``EA = partial(ExecutionAuthorization, ...)``, P3-S0-02) OR as a KEYWORD argument
    (``EA = make(constructor=ExecutionAuthorization, ...)``, P4-S0-03)."""
    if isinstance(value, ast.Name) and value.id in locals_:
        return True
    if isinstance(value, ast.Call):
        if any(isinstance(arg, ast.Name) and arg.id in locals_ for arg in value.args):
            return True
        if any(
            isinstance(kw.value, ast.Name) and kw.value.id in locals_
            for kw in value.keywords
        ):
            return True
    return False


def _default_param_alias_names(
    func: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, locals_: set[str]
) -> list[str]:
    """Parameter names whose DEFAULT value is the canonical constructor/factory.

    ``def build(EA=ExecutionAuthorization): return EA(effect_execution_authorization=True)`` binds
    ``EA`` to the canonical constructor inside ``build`` — a later ``EA(...)`` call is
    then a construction (P4-S0-03 default-parameter alias). Also handles a ``lambda``
    default (``lambda EA=ExecutionAuthorization: EA(effect_execution_authorization=True)``, P5-S0-03),
    since :class:`ast.Lambda` exposes the same ``.args`` shape."""
    names: list[str] = []
    args = func.args
    positional = list(args.posonlyargs) + list(args.args)
    defaults = list(args.defaults)
    if defaults:
        tail = positional[len(positional) - len(defaults):]
        for param, default in zip(tail, defaults, strict=True):
            if isinstance(default, ast.Name) and default.id in locals_:
                names.append(param.arg)
    for param, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        if isinstance(default, ast.Name) and default.id in locals_:
            names.append(param.arg)
    return names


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
    # AND a callable/factory construction alias (P3-S0-02): ``EA = partial(
    # ExecutionAuthorization, effect_execution_authorization=True)`` or ANY call that wraps the
    # canonical constructor as a POSITIONAL (P3-S0-02) or KEYWORD (P4-S0-03) argument
    # (a ``partial``-like factory that PRE-BINDS the carrier's fields). The wrapped name
    # becomes a constructing alias: a later ``EA()`` is then flagged (its
    # ``effect_execution_authorization`` keyword is absent / not-literal-False at the call).
    # P4-S0-03 also resolves a DEFAULT-PARAMETER alias: ``def build(EA=
    # ExecutionAuthorization): return EA(effect_execution_authorization=True)`` binds the canonical
    # constructor to the parameter ``EA``, so a call ``EA(...)`` inside is flagged.
    # Iterate to a fixpoint so a chain of aliases (``EB = partial(EA, ...)``) is fully
    # resolved.
    #
    # SCOPE (best-effort structural TRIPWIRE, P5-S0-03). This covers the enumerated
    # named binding shapes: plain NAME rebinds (``ast.Assign``), ANNOTATED rebinds
    # (``EA: object = ExecutionAuthorization``, ``ast.AnnAssign``), WALRUS rebinds
    # (``(EA := ExecutionAuthorization)``, ``ast.NamedExpr``), POSITIONAL/KEYWORD factory
    # wrapping, and DEFAULT-PARAMETER binding on both ``def`` and ``lambda``. It
    # deliberately does NOT chase the canonical constructor through an ATTRIBUTE /
    # SUBSCRIPT target (``ns.EA = ...`` / ``d["EA"] = ...``), through dynamic dispatch
    # (``getattr``/``globals()``), or through arbitrary data flow; that unbounded space
    # is a KNOWN, ACKNOWLEDGED best-effort GAP and is NOT claimed closed by this
    # structural scan. The LOAD-BEARING guarantee that no op mints replay authority is
    # NOT total AST coverage — it is (i) the live gate's byte-stable NO-ACCEPTING-BRANCH
    # structure (it consumes NOTHING as authority) and (ii) the behavioral exact-true
    # carrier test that drives the real gate. This ratchet is a best-effort tripwire for
    # KNOWN authority-reintroduction shapes, not a totality proof.
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            new_alias_targets: list[str] = []
            if isinstance(node, ast.Assign):
                if _value_aliases_canonical(node.value, locals_):
                    new_alias_targets.extend(
                        target.id
                        for target in node.targets
                        if isinstance(target, ast.Name)
                    )
            elif isinstance(node, ast.AnnAssign):
                # P5-S0-03: an ANNOTATED rebind ``EA: object = ExecutionAuthorization``.
                if (
                    node.value is not None
                    and isinstance(node.target, ast.Name)
                    and _value_aliases_canonical(node.value, locals_)
                ):
                    new_alias_targets.append(node.target.id)
            elif isinstance(node, ast.NamedExpr):
                # P5-S0-03: a WALRUS rebind ``(EA := ExecutionAuthorization)``.
                if isinstance(node.target, ast.Name) and _value_aliases_canonical(
                    node.value, locals_
                ):
                    new_alias_targets.append(node.target.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                # P4/P5-S0-03: DEFAULT-PARAMETER binding on ``def`` AND ``lambda``.
                new_alias_targets.extend(_default_param_alias_names(node, locals_))
            for name in new_alias_targets:
                if name not in locals_:
                    locals_.add(name)
                    changed = True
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

      * ``ExecutionAuthorization(...)`` (or an alias) whose retired
        ``effect_execution_authorization`` keyword is present but not the literal
        ``False`` (a ``True`` literal or an op_id/status-derived expression);
      * the ``execution_authorization_from_kernel_result(...)`` factory (or an alias)
        whose ``effect_execution_authorization_when_policy_satisfied`` is PRESENT and not the
        literal ``False`` (absent = the factory's ``False`` default, which is safe).

    This is the data-flow bite for the S0-01 op_id -> replay-authority leak: an
    explicitly supplied retired flag must be the literal
    ``effect_execution_authorization=False``. The canonical non-granting
    carrier no longer exposes that retired boolean, so an omitted constructor
    keyword and the un-set factory default are safe.

    ALIAS SCOPE (best-effort structural TRIPWIRE, P5-S0-03): alias discovery covers plain
    name rebinds, ANNOTATED rebinds, WALRUS rebinds, POSITIONAL and KEYWORD factory
    wrapping, and DEFAULT-PARAMETER binding on ``def`` and ``lambda``. It does NOT resolve
    an attribute/subscript-target rebind, dynamic dispatch, or arbitrary data flow — those
    are KNOWN, ACKNOWLEDGED best-effort GAPS, NOT claimed closed here. The load-bearing
    guarantee is the live fail-closed gate (no accepting branch) + its behavioral
    exact-true carrier test; this ratchet is a best-effort tripwire for known
    authority-reintroduction shapes, not a totality proof."""
    offenders: list[str] = []
    tree = ast.parse(source_text)
    ctor_names = _import_alias_local_names(tree, {_EXECUTION_AUTHORIZATION_CTOR})
    factory_names = _import_alias_local_names(tree, {_KERNEL_AUTHORIZATION_FACTORY})
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callee = _callee_name(node.func)
        if callee in ctor_names:
            effect_keyword = _keyword_value(node, "effect_execution_authorization")
            if effect_keyword is not None and not _is_literal_false(effect_keyword):
                offenders.append(f"{relpath}:{node.lineno}")
            continue
        if callee in factory_names:
            keyword = _keyword_value(node, "effect_execution_authorization_when_policy_satisfied")
            if keyword is not None and not _is_literal_false(keyword):
                offenders.append(f"{relpath}:{node.lineno}")
            continue
        # P3/P4-S0-02/03: a callable-factory (``partial``/wrapper) call that WRAPS the
        # canonical constructor as a POSITIONAL (P3) or KEYWORD (P4) argument and
        # PRE-BINDS a replay-grant keyword (``effect_execution_authorization`` not-literal-False) is
        # itself a grant construction — flag it at the wrapping site even if the
        # resulting alias is never subsequently called in the waist.
        wraps_ctor = any(
            isinstance(arg, ast.Name) and arg.id in ctor_names for arg in node.args
        ) or any(
            isinstance(kw.value, ast.Name) and kw.value.id in ctor_names
            for kw in node.keywords
        )
        if wraps_ctor:
            keyword = _keyword_value(node, "effect_execution_authorization")
            if keyword is not None and not _is_literal_false(keyword):
                offenders.append(f"{relpath}:{node.lineno}")
    return offenders


def test_apply_waist_execution_authorization_is_never_effect_execution_authorization() -> None:
    """S0-05(a): no function in the FI apply/replay/cert waist constructs an
    ``ExecutionAuthorization`` that is replay-authorized (or flows op_id/status into
    replay authority). The only acceptable value is the literal ``effect_execution_authorization=
    False``. This is the AST ratchet the pre-fix op_id->authority grant would fail."""
    offenders: list[str] = []
    for relpath in _AUTHORITY_CONTAINMENT_WAIST:
        offenders.extend(_execution_authorization_replay_offenders(_src(relpath), relpath))
    assert offenders == [], (
        "an ExecutionAuthorization in the apply/replay containment waist is "
        f"replay-authorized (or op_id/status-derived): {offenders}; no op's identity "
        "or a landed result may flow into replay authority — the only permitted value "
        "here is effect_execution_authorization=False (authority containment S0-01)"
    )


def test_effect_execution_authorization_ratchet_bites_a_reintroduced_leak() -> None:
    """PROVE THE RATCHET BITES: the AST scan flags the exact pre-fix op_id grant
    (``effect_execution_authorization=True``) and an op_id-derived flow, and passes the neutral
    ``effect_execution_authorization=False``."""
    leak_true = "ExecutionAuthorization(executable=True, effect_execution_authorization=True)"
    leak_flow = (
        "ExecutionAuthorization(executable=True, "
        "effect_execution_authorization=bool(rop.op_id))"
    )
    neutral = "ExecutionAuthorization(executable=True, effect_execution_authorization=False)"
    assert _execution_authorization_replay_offenders(leak_true, "synthetic.py")
    assert _execution_authorization_replay_offenders(leak_flow, "synthetic.py")
    assert _execution_authorization_replay_offenders(neutral, "synthetic.py") == []


def test_effect_execution_authorization_ratchet_bites_alias_and_factory_grants() -> None:
    """PROVE THE RATCHET BITES (S0-03 b): a constructor ALIAS and the kernel-result
    FACTORY (the two shapes sol showed slipping past the literal-name scan) are both
    flagged, while the factory with the un-set default (``False``) passes."""
    alias_ctor = (
        "from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization as EA\n"
        "x = EA(executable=True, effect_execution_authorization=True)\n"
    )
    rebind_alias = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA = ExecutionAuthorization\n"
        "x = EA(executable=True, effect_execution_authorization=True)\n"
    )
    factory_grant = (
        "from lawvm.core.execution_authorization import "
        "execution_authorization_from_kernel_result\n"
        "x = execution_authorization_from_kernel_result(result, executable=True, "
        'owner_phase="apply", effect_execution_authorization_when_policy_satisfied=True)\n'
    )
    factory_default_safe = (
        "from lawvm.core.execution_authorization import "
        "execution_authorization_from_kernel_result\n"
        "x = execution_authorization_from_kernel_result(result, executable=True, "
        'owner_phase="apply")\n'
    )
    # P3-S0-02: the ``partial``/callable-factory construction sol showed slipping past
    # the name-flow scan — both the wrapping site AND the later call must be caught.
    partial_factory = (
        "from functools import partial\n"
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA = partial(ExecutionAuthorization, executable=True, effect_execution_authorization=True)\n"
        "x = EA()\n"
    )
    # A partial that pre-binds NOTHING but is later CALLED with a grant is still caught
    # via the alias (the resulting ``EA`` is a constructing alias).
    partial_alias_only = (
        "from functools import partial\n"
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA = partial(ExecutionAuthorization, executable=True)\n"
        "x = EA(effect_execution_authorization=True)\n"
    )
    # A partial pre-binding the SAFE literal ``False`` and never re-granting passes.
    partial_factory_safe = (
        "from functools import partial\n"
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA = partial(ExecutionAuthorization, executable=True, effect_execution_authorization=False)\n"
        "x = EA(effect_execution_authorization=False)\n"
    )
    assert _execution_authorization_replay_offenders(alias_ctor, "synthetic.py")
    assert _execution_authorization_replay_offenders(rebind_alias, "synthetic.py")
    assert _execution_authorization_replay_offenders(factory_grant, "synthetic.py")
    assert _execution_authorization_replay_offenders(partial_factory, "synthetic.py")
    assert _execution_authorization_replay_offenders(partial_alias_only, "synthetic.py")
    assert (
        _execution_authorization_replay_offenders(factory_default_safe, "synthetic.py")
        == []
    )
    assert (
        _execution_authorization_replay_offenders(partial_factory_safe, "synthetic.py")
        == []
    )


def test_effect_execution_authorization_ratchet_bites_keyword_and_default_factory_aliases() -> None:
    """PROVE THE RATCHET BITES (P4-S0-03): the KEYWORD-arg factory wrapping and the
    DEFAULT-PARAMETER binding sol showed slipping past the positional-only alias scan
    are both flagged; the default-parameter binding with the safe literal ``False``
    passes."""
    # sol bypass #1: the canonical constructor wrapped as a KEYWORD arg of a factory,
    # pre-binding a grant. Both the wrapping site and the resulting ``EA()`` alias fire.
    keyword_factory = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA = make(constructor=ExecutionAuthorization, effect_execution_authorization=True)\n"
        "x = EA()\n"
    )
    # sol bypass #2: the canonical constructor as a DEFAULT PARAMETER value; the call
    # inside the function grants replay authority.
    default_param = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "def build(EA=ExecutionAuthorization):\n"
        "    return EA(executable=True, effect_execution_authorization=True)\n"
    )
    # A default-parameter alias that only ever constructs the SAFE literal ``False`` passes.
    default_param_safe = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "def build(EA=ExecutionAuthorization):\n"
        "    return EA(executable=True, effect_execution_authorization=False)\n"
    )
    assert _execution_authorization_replay_offenders(keyword_factory, "synthetic.py")
    assert _execution_authorization_replay_offenders(default_param, "synthetic.py")
    assert (
        _execution_authorization_replay_offenders(default_param_safe, "synthetic.py")
        == []
    )


def test_effect_execution_authorization_ratchet_bites_annotated_walrus_lambda_aliases() -> None:
    """PROVE THE RATCHET BITES (P5-S0-03): the three alias idioms sol found slipping past
    the plain-``Assign``/``def``-default scan — an ANNOTATED rebind
    (``EA: object = ExecutionAuthorization``), a WALRUS rebind
    (``(EA := ExecutionAuthorization)``), and a ``lambda`` DEFAULT-PARAMETER binding — are
    all flagged when the aliased call grants replay authority; the ``lambda`` default that
    only constructs the safe literal ``False`` passes."""
    annotated_rebind = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "EA: object = ExecutionAuthorization\n"
        "x = EA(executable=True, effect_execution_authorization=True)\n"
    )
    walrus_rebind = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "y = (EA := ExecutionAuthorization)\n"
        "x = EA(executable=True, effect_execution_authorization=True)\n"
    )
    lambda_default = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "build = lambda EA=ExecutionAuthorization: "
        "EA(executable=True, effect_execution_authorization=True)\n"
    )
    lambda_default_safe = (
        "from lawvm.core.execution_authorization import ExecutionAuthorization\n"
        "build = lambda EA=ExecutionAuthorization: "
        "EA(executable=True, effect_execution_authorization=False)\n"
    )
    assert _execution_authorization_replay_offenders(annotated_rebind, "synthetic.py")
    assert _execution_authorization_replay_offenders(walrus_rebind, "synthetic.py")
    assert _execution_authorization_replay_offenders(lambda_default, "synthetic.py")
    assert (
        _execution_authorization_replay_offenders(lambda_default_safe, "synthetic.py")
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
    ``return`` (e.g. ``if authorization.effect_execution_authorization: return``, or an early-out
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
        "    if authorization is not None and authorization.effect_execution_authorization:\n"
        "        return\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(1)\n"
    )
    local_keyed = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    shape_ok = type(authorization) is C and authorization.effect_execution_authorization is True\n"
        "    if shape_ok:\n"
        "        return\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(1)\n"
    )
    clean = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    shape_ok = type(authorization) is C and authorization.effect_execution_authorization is True\n"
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
# P3-S0-01 — the gate must UNCONDITIONALLY strict-block (post-domination), not
# merely "have no accepting return". A conditional-block shape that falls through
# for an exact-True carrier WITHOUT emitting the block is caught here.
# ---------------------------------------------------------------------------

_PROOF_REQUIRED_FINDING_CODE_NAME = "REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE"


def _is_proof_required_blocking_append(node: ast.stmt) -> bool:
    """True iff ``node`` is the SPECIFIC unconditional proof-required blocking emission
    ``findings_out.append(Finding(kind=<proof-required code>, ..., blocking=True, ...))``
    — the strict-block every strict path through the gate must reach."""
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
        return False
    call = node.value
    func = call.func
    if not (
        isinstance(func, ast.Attribute)
        and func.attr == "append"
        and isinstance(func.value, ast.Name)
        and func.value.id == "findings_out"
    ):
        return False
    if not call.args:
        return False
    finding = call.args[0]
    if not (isinstance(finding, ast.Call) and _callee_name(finding.func) == "Finding"):
        return False
    kind_kw = _keyword_value(finding, "kind")
    blocking_kw = _keyword_value(finding, "blocking")
    kind_ok = (
        kind_kw is not None
        and isinstance(kind_kw.value, ast.Name)
        and kind_kw.value.id == _PROOF_REQUIRED_FINDING_CODE_NAME
    )
    blocking_ok = (
        blocking_kw is not None
        and isinstance(blocking_kw.value, ast.Constant)
        and blocking_kw.value.value is True
    )
    return kind_ok and blocking_ok


def _gate_unconditional_block_offenders(source_text: str, relpath: str) -> list[str]:
    """Offenders when the gate cannot be SHOWN to unconditionally strict-block.

    Post-domination liveness (P3-S0-01). The AST ``return`` scan
    (``_gate_accepting_branch_offenders``) proves the ONLY ``return`` is the permissive
    ``if not is_strict: return`` early-out, but it does NOT prove that every strict path
    REACHES the proof-required block. This ratchet establishes that structurally: the
    SPECIFIC proof-required blocking emission must be a DIRECT (unconditional) child of
    the gate's function body — nothing nested inside an ``if``/``for``/``while``/``try``/
    ``with`` — positioned AFTER the sole permissive early-out.

    Together the two ratchets pin post-domination: the only exit before the emission is
    the ``not is_strict`` early-out, so on any strict path control cannot leave the
    function before hitting the unconditional emission. sol's conditional-block shape
    (``if not authorization.effect_execution_authorization: findings_out.append(...)``), which falls
    through for an exact-True carrier WITHOUT blocking, has NO unconditional emission and
    is flagged."""
    gate = _find_func(source_text, _AUTHORITY_GATE_FUNC)
    if gate is None:
        return [f"{relpath}::{_AUTHORITY_GATE_FUNC} not found"]
    body = gate.body
    emission_indices = [
        index for index, stmt in enumerate(body) if _is_proof_required_blocking_append(stmt)
    ]
    if not emission_indices:
        return [
            f"{relpath}::{_AUTHORITY_GATE_FUNC} has no UNCONDITIONAL proof-required "
            "blocking emission as a direct body statement (a strict path could fall "
            "through without strict-blocking)"
        ]
    # The permissive early-out (a direct-body ``if not is_strict:`` whose body returns)
    # must PRECEDE the emission — otherwise a non-strict call would also block.
    guard_indices = [
        index
        for index, stmt in enumerate(body)
        if isinstance(stmt, ast.If)
        and _is_not_is_strict_test(stmt.test)
        and any(isinstance(inner, ast.Return) for inner in stmt.body)
    ]
    if guard_indices and min(emission_indices) < min(guard_indices):
        return [
            f"{relpath}::{_AUTHORITY_GATE_FUNC} proof-required emission precedes the "
            "permissive early-out (a non-strict call would also block)"
        ]
    return []


def test_authority_gate_unconditionally_strict_blocks() -> None:
    """P3-S0-01: the REAL gate reaches its proof-required block on EVERY strict path —
    the block is an unconditional direct-body emission after the sole permissive
    ``if not is_strict: return``. This is the post-domination the ``return``-only scan
    cannot establish. Together with the behavioral exact-true-carrier test (which drives
    the real gate), it is a strong best-effort TRIPWIRE against a conditional-block gate
    that silently drops the block for an exact-True carrier — it makes such a regression
    much harder to introduce UNDETECTED, but it is a structural check over KNOWN shapes,
    not a proof that no reintroduction is possible."""
    offenders = _gate_unconditional_block_offenders(
        _src("finland/apply_resolved_op.py"), "finland/apply_resolved_op.py"
    )
    assert offenders == [], (
        "the per-op execution-authorization gate cannot be shown to unconditionally "
        f"strict-block on every strict path: {offenders}; a strict state-mutating op "
        "could fall through without the proof-required block (authority containment "
        "P3-S0-01)"
    )


def test_gate_unconditional_block_ratchet_bites() -> None:
    """PROVE THE RATCHET BITES (P3-S0-01): sol's conditional-block shape — which falls
    through for an exact-True carrier WITHOUT blocking — is flagged, whether it nests a
    real proof-required emission or appends a non-finding; the unconditional-block gate
    passes."""
    # sol's exact shape: the append is a non-finding AND is conditionally nested.
    sol_fallthrough = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    if not is_strict:\n"
        "        return\n"
        "    if not authorization.effect_execution_authorization:\n"
        "        findings_out.append(1)\n"
    )
    # A subtler variant: a REAL proof-required blocking emission, but nested inside a
    # carrier-keyed ``if`` so an exact-True carrier skips it (falls through unblocked).
    conditional_real_block = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    if not is_strict:\n"
        "        return\n"
        "    if not authorization.effect_execution_authorization:\n"
        "        findings_out.append(Finding("
        f"kind={_PROOF_REQUIRED_FINDING_CODE_NAME}, blocking=True))\n"
    )
    # The clean gate: the proof-required block is an UNCONDITIONAL direct-body emission
    # after the sole permissive early-out.
    clean = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    authorization = _resolve(rop)\n"
        "    if authorization.effect_execution_authorization:\n"
        "        run_future_policy_check(authorization)\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding("
        f"kind={_PROOF_REQUIRED_FINDING_CODE_NAME}, role='violation', blocking=True))\n"
    )
    assert _gate_unconditional_block_offenders(sol_fallthrough, "synthetic.py")
    assert _gate_unconditional_block_offenders(conditional_real_block, "synthetic.py")
    assert _gate_unconditional_block_offenders(clean, "synthetic.py") == []


# ---------------------------------------------------------------------------
# P4-S0-01 — the gate must operate on the CALLER-OWNED ``findings_out`` ledger. A
# post-domination-clean gate that REBINDS (``findings_out = []``), CLEARS
# (``findings_out.clear()``), or DELETES (``del findings_out[...]`` / slice-assign)
# the ledger before/after appending would leave the caller's list empty even though
# an append "ran" — the unconditional-block scan cannot see the swapped/emptied target.
# ---------------------------------------------------------------------------

_LEDGER_PARAM = "findings_out"
# Only IN-PLACE GROWTH of the caller-owned ledger is permitted; anything that could
# rebind or drop it is forbidden.
_LEDGER_SAFE_METHODS = frozenset({"append", "extend"})
# P5-S0-02: known list-DESTRUCTIVE mutators (everything that could DROP / EMPTY / SWAP /
# reorder-away the block) MINUS the safe in-place growth methods. Applied to the ledger
# via an UNBOUND / qualified call (``list.clear(findings_out)``) — where ``findings_out``
# is the receiver ARGUMENT rather than the ``.attr`` receiver — these drop the caller's
# block just like ``findings_out.clear()``.
_LEDGER_DESTRUCTIVE_MUTATORS = frozenset(
    {
        "clear",
        "pop",
        "remove",
        "insert",
        "sort",
        "reverse",
        "__delitem__",
        "__setitem__",
        "__init__",
        "__iadd__",
        "__imul__",
    }
)


def _ledger_root_name(node: ast.expr) -> str:
    """Base ``Name`` of an assignment/delete target, unwrapping Subscript/Attribute
    (so ``findings_out``, ``findings_out[:]``, ``findings_out.x`` all root at the same
    name)."""
    cursor: ast.expr = node
    while isinstance(cursor, (ast.Subscript, ast.Attribute)):
        cursor = cursor.value
    return cursor.id if isinstance(cursor, ast.Name) else ""


def _flatten_assign_targets(targets: list[ast.expr]) -> list[ast.expr]:
    """Flatten tuple/list DESTRUCTURING and starred targets so ``findings_out, x = ...``
    and ``[findings_out] = ...`` and ``*findings_out, x = ...`` each expose
    ``findings_out`` as an individual target (P5-S0-02)."""
    flat: list[ast.expr] = []
    stack = list(targets)
    while stack:
        target = stack.pop()
        if isinstance(target, (ast.Tuple, ast.List)):
            stack.extend(target.elts)
        elif isinstance(target, ast.Starred):
            stack.append(target.value)
        else:
            flat.append(target)
    return flat


def _gate_ledger_integrity_offenders(source_text: str, relpath: str) -> list[str]:
    """Offenders when the gate REBINDS, CLEARS, or DELETES the caller-owned
    ``findings_out`` ledger anywhere in its body (P4-S0-01).

    The proof-required blocking append must land on the ORIGINAL caller-supplied
    ``findings_out`` list so the caller observes the block. A gate that does
    ``findings_out = []`` (rebind to a fresh local), ``findings_out, x = [], None``
    (DESTRUCTURING rebind), ``(findings_out := [])`` (WALRUS rebind),
    ``findings_out.clear()`` / ``list.clear(findings_out)`` (bound OR unbound clear),
    ``getattr(findings_out, "clear")()`` (dynamic mutator), ``del findings_out[...]`` /
    ``findings_out[:] = []`` (drop the ledger) before or after appending leaves the
    caller's ledger empty even though the append executed — the
    ``_gate_unconditional_block_offenders`` post-domination scan cannot see that the
    append target was swapped or emptied. This ratchet forbids any assignment/delete
    TARGETING the ledger (as a Name, a tuple/list/starred destructuring element, a walrus
    target, a subscript, or an attribute), any method call ON it other than in-place
    growth (``.append`` / ``.extend``), any UNBOUND/qualified destructive mutator applied
    to it as the receiver ARGUMENT (``list.clear(findings_out)``), and a ``getattr``-style
    dynamic mutator lookup on it. Passing ``findings_out`` as an argument to a NEUTRAL
    helper (``gate(..., findings_out=findings_out)``) is NOT a mutation of the ledger
    binding and is allowed.

    SCOPE (best-effort structural TRIPWIRE, P5-S0-02). This covers the enumerated
    ledger-drop idioms above. It does NOT close arbitrary aliasing/data flow (rebinding
    ``x = findings_out`` then ``x.clear()``, passing the ledger into a helper that mutates
    it, or a fully dynamic dispatch through ``globals()``/an imported mutator). That
    unbounded space is a KNOWN, ACKNOWLEDGED best-effort GAP. The load-bearing guarantee
    that a strict caller observes the block is NOT this AST scan — it is the live gate's
    byte-stable structure (the append is the sole, unconditional, direct-body emission on
    the caller-owned ``findings_out``) and the behavioral exact-true carrier test that
    drives the real gate. This is a tripwire for known ledger-drop shapes, not a totality
    proof."""
    gate = _find_func(source_text, _AUTHORITY_GATE_FUNC)
    if gate is None:
        return [f"{relpath}::{_AUTHORITY_GATE_FUNC} not found"]
    offenders: list[str] = []
    for node in ast.walk(gate):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            # P5-S0-02: ``ast.NamedExpr`` catches a WALRUS rebind ``(findings_out := [])``.
            targets = [node.target]
        elif isinstance(node, ast.Delete):
            targets = list(node.targets)
        # P5-S0-02: flatten tuple/list DESTRUCTURING (``findings_out, x = [], None``) so
        # the ledger name is exposed even when it is one element of a compound target.
        if any(
            _ledger_root_name(target) == _LEDGER_PARAM
            for target in _flatten_assign_targets(targets)
        ):
            offenders.append(f"{relpath}:{getattr(node, 'lineno', 0)}")
        if isinstance(node, ast.Call):
            # A method call ON the ledger (``findings_out.clear()``) other than growth.
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == _LEDGER_PARAM
                and node.func.attr not in _LEDGER_SAFE_METHODS
            ):
                offenders.append(f"{relpath}:{getattr(node, 'lineno', 0)}")
            # P5-S0-02: an UNBOUND / qualified destructive mutator applied to the ledger
            # as its receiver ARGUMENT (``list.clear(findings_out)`` / ``list.pop(
            # findings_out)``): the ledger is the first positional arg to a known list
            # DROP/EMPTY/SWAP mutator, so the caller's block is lost.
            elif (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in _LEDGER_DESTRUCTIVE_MUTATORS
                and node.args
                and _ledger_root_name(node.args[0]) == _LEDGER_PARAM
            ):
                offenders.append(f"{relpath}:{getattr(node, 'lineno', 0)}")
            # P5-S0-02: a ``getattr``-style dynamic mutator lookup on the ledger
            # (``getattr(findings_out, "clear")()``) to any method other than growth.
            elif (
                isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and _ledger_root_name(node.args[0]) == _LEDGER_PARAM
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
                and node.args[1].value not in _LEDGER_SAFE_METHODS
            ):
                offenders.append(f"{relpath}:{getattr(node, 'lineno', 0)}")
    return offenders


def test_authority_gate_preserves_caller_owned_ledger() -> None:
    """P4-S0-01 (best-effort TRIPWIRE, P6-S0-03). The REAL gate contains NONE of the
    ENUMERATED direct ledger-drop idioms on ``findings_out`` — no rebind, no
    ``.clear()`` / destructive method, no unbound/qualified mutator with the ledger as
    receiver, no ``getattr``-dynamic mutator, no delete/slice-assign. This is a tripwire
    over those enumerated shapes, consistent with the scoped disclaimer on
    ``_gate_ledger_integrity_offenders``; it is NOT a total data-flow proof and does NOT
    follow aliasing (``x = findings_out; x.clear()``) or a helper mutating its arg. The
    load-bearing guarantee that a strict caller observes the block is the behavioral
    exact-true-carrier test plus the live gate's no-accepting-branch / unconditional
    direct-body append structure — not this AST scan."""
    offenders = _gate_ledger_integrity_offenders(
        _src("finland/apply_resolved_op.py"), "finland/apply_resolved_op.py"
    )
    assert offenders == [], (
        "the per-op execution-authorization gate rebinds/clears/deletes the "
        f"caller-owned findings_out ledger: {offenders}; the proof-required block must "
        "land on the original caller ledger, else the caller sees no block even though "
        "an append ran (authority containment P4-S0-01)"
    )


def test_gate_ledger_integrity_ratchet_bites() -> None:
    """PROVE THE RATCHET BITES (P4-S0-01): sol's ``findings_out = []``-then-append and
    ``append``-then-``findings_out.clear()`` shapes — which drop the caller's ledger even
    though an append "ran" — are flagged, as are ``del findings_out[:]`` and slice-assign;
    the live unchanged gate (which only ``.append``s to the caller ledger) passes."""
    rebind_then_append = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if authorization.effect_execution_authorization:\n"
        "        findings_out = []\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
    )
    append_then_clear = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
        "    if authorization.effect_execution_authorization:\n"
        "        findings_out.clear()\n"
    )
    del_ledger = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    del findings_out[:]\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
    )
    slice_assign = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    findings_out[:] = []\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
    )
    # P5-S0-02: the four idioms sol found slipping past the P4 scan.
    destructure_rebind = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if authorization.effect_execution_authorization:\n"
        "        findings_out, x = [], None\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
    )
    walrus_rebind = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if authorization.effect_execution_authorization and (findings_out := []):\n"
        "        pass\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
    )
    qualified_unbound_clear = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
        "    if authorization.effect_execution_authorization:\n"
        "        list.clear(findings_out)\n"
    )
    getattr_mutator = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if not is_strict:\n"
        "        return\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
        "    if authorization.effect_execution_authorization:\n"
        '        getattr(findings_out, "clear")()\n'
    )
    assert _gate_ledger_integrity_offenders(rebind_then_append, "synthetic.py")
    assert _gate_ledger_integrity_offenders(append_then_clear, "synthetic.py")
    assert _gate_ledger_integrity_offenders(del_ledger, "synthetic.py")
    assert _gate_ledger_integrity_offenders(slice_assign, "synthetic.py")
    assert _gate_ledger_integrity_offenders(destructure_rebind, "synthetic.py")
    assert _gate_ledger_integrity_offenders(walrus_rebind, "synthetic.py")
    assert _gate_ledger_integrity_offenders(qualified_unbound_clear, "synthetic.py")
    assert _gate_ledger_integrity_offenders(getattr_mutator, "synthetic.py")
    # A NEUTRAL helper that merely RECEIVES the ledger (does not mutate its binding) is
    # still allowed — no false positive on the legitimate pass-through.
    neutral_passthrough = (
        f"def {_AUTHORITY_GATE_FUNC}(*, rop, is_strict, source_statute, findings_out):\n"
        "    if not is_strict:\n"
        "        return\n"
        "    emit_diagnostic(findings_out)\n"
        "    findings_out.append(Finding(kind=X, blocking=True))\n"
    )
    assert _gate_ledger_integrity_offenders(neutral_passthrough, "synthetic.py") == []
    # The live unchanged gate passes (it only .append()s to the caller-owned ledger).
    assert (
        _gate_ledger_integrity_offenders(
            _src("finland/apply_resolved_op.py"), "finland/apply_resolved_op.py"
        )
        == []
    )


def test_gate_behaviorally_strict_blocks_even_an_exact_true_carrier(monkeypatch) -> None:
    """BEHAVIORAL bite (P3-S0-01): a STRICT call whose resolver is forced to return an
    exact-type ``ExecutionAuthorization`` with ``effect_execution_authorization is True`` (the shape
    sol's fall-through gate would consume) STILL emits the proof-required blocking
    finding — the live gate does NOT fall through. Proves the unconditional block is
    real behavior, not only an AST shape."""
    from types import SimpleNamespace

    import lawvm.finland.apply_resolved_op as apply_mod
    from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization

    exact_true_carrier = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="synthetic-exact-true",
        authorization_rule_id="synthetic-exact-true",
        owner_phase="apply",
        strict_disposition="record",
        safe_default="synthetic",
    )
    monkeypatch.setattr(
        apply_mod,
        "_resolve_op_execution_authorization",
        lambda rop: exact_true_carrier,
    )
    findings_out: list[Any] = []
    apply_mod._gate_execution_authorization_at_op(
        rop=cast(Any, SimpleNamespace(op_id="forged-op-id")),
        is_strict=True,
        source_statute="482/2024",
        findings_out=findings_out,
    )
    blocking = [
        f
        for f in findings_out
        if getattr(f, "kind", "") == apply_mod.REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE
        and getattr(f, "blocking", False) is True
    ]
    assert blocking, (
        "the strict gate did NOT emit the proof-required block for an exact-True "
        "carrier; a effect_execution_authorization carrier was consumed as authority (P3-S0-01)"
    )


# ---------------------------------------------------------------------------
# S0-03 (c) — ratchet a concrete strict-consolidated-law WRITE, not a name prefix.
# ---------------------------------------------------------------------------

_STRICT_LAW_WRITE_PHRASE = re.compile(r"strict[\W_]{0,4}consolidated", re.IGNORECASE)
# Enumerated file-write SINK callees. Broadened past ``.write_text``/``.write_bytes`` to
# the ordinary artifact-write sinks sol showed slipping past the two-name recognizer
# (``.write``/``json.dump``/``.writelines``/``.writestr``) (P3-S0-03).
_WRITE_API_CALLEES = frozenset(
    {"write_text", "write_bytes", "write", "writelines", "writestr", "dump"}
)


def _module_string_constants(tree: ast.AST) -> dict[str, set[str]]:
    """Map every ``name = "<literal>"`` (module- or function-level) to its string
    constant value(s). Used to follow a ONE-ASSIGNMENT string indirection into a write
    sink — sol's ``payload = "strict consolidated law"; ... write_text(payload)`` (the
    literal lives outside the write call's AST subtree) (P3-S0-03)."""
    constants: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants.setdefault(target.id, set()).add(node.value.value)
    return constants


def _strict_artifact_write_offenders(source_text: str, relpath: str) -> list[str]:
    """Any enumerated file-write SINK call whose argument constructs a
    STRICT-CONSOLIDATED-LAW artifact (content match), regardless of the callable's NAME.

    Recognizes the phrase both as a literal inside the write call's AST subtree AND via
    a ONE-ASSIGNMENT string indirection (a ``name = "<phrase>"`` bound anywhere in the
    module then referenced in the write). This bites sol's
    ``payload = "strict consolidated law"; ship_artifact = lambda r: r.write_text(payload)``
    that the constant-literal-only scan misses (P3-S0-03).

    SCOPE (honest): this proves no enumerated write sink passes a strict-consolidated-law
    string CONSTANT (direct or one-assignment-indirected) to a file write. It does NOT
    prove the absence of a publisher that builds the payload FULLY DYNAMICALLY or IMPORTS
    it from another module through a NEUTRALLY-NAMED sink (e.g. ``emit(payload)`` where
    ``payload`` is imported): that complementary space is NOT closed by any ratchet. The
    name-prefix/symbol publisher ratchets, the legacy-carrier no-CALL-SITE check, and
    the gate MITIGATE it (a strict-publisher-named symbol or a legacy-carrier CALL SITE would
    trip) but do not close it — a neutrally-named dynamic/imported-payload write is a
    RESIDUAL this structural census does not catch."""
    offenders: list[str] = []
    try:
        tree = ast.parse(source_text)
    except SyntaxError:  # pragma: no cover - defensive
        return offenders
    name_constants = _module_string_constants(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _callee_name(node.func) not in _WRITE_API_CALLEES:
            continue
        flagged = False
        for inner in ast.walk(node):
            if (
                isinstance(inner, ast.Constant)
                and isinstance(inner.value, str)
                and _STRICT_LAW_WRITE_PHRASE.search(inner.value)
            ):
                flagged = True
                break
            if isinstance(inner, ast.Name) and any(
                _STRICT_LAW_WRITE_PHRASE.search(value)
                for value in name_constants.get(inner.id, ())
            ):
                flagged = True
                break
        if flagged:
            offenders.append(f"{relpath}:{node.lineno}")
    return offenders


def test_no_strict_consolidated_law_write_exists() -> None:
    """S0-03(c)/P3-S0-03: no enumerated write sink passes a strict-consolidated-law
    string constant (directly or via a one-assignment indirection) to a file write —
    the whole vertical is dry-run only. Name-independent, content-based, over a broadened
    sink set. (Stated scope: enumerated-sink + direct/one-assignment-constant payload
    writes. A FULLY DYNAMIC or IMPORTED payload through a neutrally-named sink is NOT
    covered by this test and is NOT fully closed by any ratchet; the publisher-symbol
    ratchets + carrier fence + gate only MITIGATE that residual.)"""
    found: list[str] = []
    for path in _iter_src_modules():
        found.extend(
            _strict_artifact_write_offenders(
                path.read_text(encoding="utf-8"), _module_key(path)
            )
        )
    assert found == [], (
        "a strict-consolidated-law write appeared: "
        f"{found}; such a write must be gated at an exact-subject/state phase-local "
        "admission boundary, not landed as a file write (authority containment S0-03/§1.7)"
    )


def test_strict_artifact_write_ratchet_bites() -> None:
    """PROVE THE RATCHET BITES: the anonymous lambda publisher AND sol's one-assignment
    string indirection AND a broadened sink (``.write``) are all flagged by content; an
    innocuous write passes."""
    anonymous_publisher = (
        'ship_artifact = lambda result: result.write_text("strict consolidated law")\n'
    )
    # sol's one-assignment indirection: the literal is NOT in the write call subtree.
    one_assignment_indirection = (
        'payload = "strict consolidated law"\n'
        "ship_artifact = lambda result: result.write_text(payload)\n"
    )
    # A broadened sink (``.write``) via the indirection is also caught.
    broadened_sink = (
        'payload = "a strict-consolidated ruling"\n'
        "handle.write(payload)\n"
    )
    assert _strict_artifact_write_offenders(anonymous_publisher, "synthetic.py")
    assert _strict_artifact_write_offenders(one_assignment_indirection, "synthetic.py")
    assert _strict_artifact_write_offenders(broadened_sink, "synthetic.py")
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
        f"appeared: {found}; a strict write must be gated at an exact-subject/state "
        "phase-local admission boundary, and this ratchet must be consciously updated when that boundary "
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
    assert authorization.assessment_satisfied is False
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
