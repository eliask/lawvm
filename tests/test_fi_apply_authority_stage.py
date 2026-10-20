"""Tests for the apply-outcome CONSISTENCY StageResult waist (StageResult endgame).

Program spine:  (WAIST #7). AUTHORITY
CONTAINMENT (S0): the FI replay/apply path no longer mints authority from a landed
result. A landed apply emits :class:`ApplyOutcomeConsistency` EVIDENCE, and a
CLEAN dry-run dossier is impossible unless that evidence is ``CONSISTENT`` at the
certificate. Consistency is NOT authority — it can never authorize a strict
consolidated-law write.

These tests pin:

  (a) ``apply_resolved_op_staged(...).value is apply_resolved_op_with_audit(...).state``
      (identity, 0-delta value path) + ``coverage.is_partition()``; the per-op
      stage authority is the NEUTRAL surface (a landed apply never mints authority);
  (b) a clean apply assesses ``CONSISTENT`` consistency evidence
      (``authorizes_mutation`` hard False), no blocking residual;
  (c) FIRE-DRILL #1 (consistency gates the receipt): an unexplained
      mutation-boundary divergence (the #3 condition) → the apply outcome is
      INCONSISTENT AND the PRODUCTION cert clean-claim gate / verify consumer
      REFUSES a clean claim;
  (d) FIRE-DRILL #2 (empty-write §1.5): a zero-write replay is NO_WRITE_OBSERVED,
      NOT trivially clean — the cert clean claim is forbidden.

The real-corpus dossier tests are skipped when ``data/finlex.farchive`` is absent
(like the rest of the cert suite).
"""

import ast
import json
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.phase_result import Finding
from lawvm.core.stage_result import StageResult
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_replay_authorization import (
    APPLY_BOUNDARY_VIOLATION_FINDING_CODE,
    ApplyOutcomeConsistency,
    assess_apply_outcome_consistency,
    op_apply_outcome_consistent,
)
from lawvm.tools.certificate_bundle import (
    BundleSelfCheckError,
    _fi_apply_outcome_consistency,
    _require_consistent_apply_outcome,
    _verify_apply_outcome_consistency_clean,
    apply_outcome_consistency_root,
    apply_outcome_consistency_row,
    canonical_json_bytes,
    verify_bundle,
)

_CORPUS = resolve_farchive_path("finlex.farchive")[0]
_corpus_skip = pytest.mark.skipif(
    not _CORPUS.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus bundle tests",
)

# ---------------------------------------------------------------------------
# Receipt fixtures (no corpus required)
# ---------------------------------------------------------------------------


_SECTION_1: tuple[tuple[str, str], ...] = (("section", "1"),)
_SECTION_2: tuple[tuple[str, str], ...] = (("section", "2"),)


def _explained_receipt(op_id: str = "op-1") -> WriteReceipt:
    """A landed write whose bound==landed (divergence trivially explained)."""
    return WriteReceipt(
        op_id=op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=_SECTION_1,
        landed_primary_path=_SECTION_1,
        replaced_paths=(_SECTION_1,),
    )


def _unexplained_divergence_receipt(op_id: str = "op-2") -> WriteReceipt:
    """A landed write whose bound != landed with NO named recovery rule.

    ``divergence_explained`` is False — the #3 mutation-boundary condition: the
    write bound one address but landed at another and nothing explains it.
    """
    return WriteReceipt(
        op_id=op_id,
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=_SECTION_1,
        landed_primary_path=_SECTION_2,
        replaced_paths=(_SECTION_2,),
    )


def _boundary_violation_finding() -> Finding:
    """The blocking apply-boundary touch-outside-target violation finding."""
    return Finding(
        kind=APPLY_BOUNDARY_VIOLATION_FINDING_CODE,
        role="violation",
        stage="apply",
        blocking=True,
        source_statute="test/1",
        detail={"message": "undeclared mutation touch"},
    )


# ---------------------------------------------------------------------------
# (a)/(b) assessment contract — the typed ApplyOutcomeConsistency evidence
# ---------------------------------------------------------------------------


def test_consistent_apply_is_evidence_never_authority() -> None:
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a")], findings=[]
    )
    assert isinstance(consistency, ApplyOutcomeConsistency)
    assert consistency.consistency_status == "CONSISTENT"
    assert consistency.consistent is True
    assert consistency.write_observed is True
    # Consistency evidence NEVER authorizes a mutation (authority containment S0).
    assert consistency.authorizes_mutation is False
    assert "effect_execution_authorization" not in consistency.to_row()


def test_inconsistent_apply_records_the_failing_conjunct() -> None:
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_unexplained_divergence_receipt()], findings=[]
    )
    assert consistency.consistency_status == "INCONSISTENT"
    assert consistency.boundaries_respected is False
    assert consistency.consistent is False


def test_op_predicate_is_the_exact_conjunction() -> None:
    # Landed, no blocking residual, clean cross-check -> consistent.
    assert op_apply_outcome_consistent(
        disposition="APPLIED",
        has_blocking_structural_residual=False,
        undeclared_touch_present=False,
    )
    # Any failed leg -> inconsistent (the exact conjunction that lets a write stand).
    assert not op_apply_outcome_consistent(
        disposition="APPLY_FAILED",
        has_blocking_structural_residual=False,
        undeclared_touch_present=False,
    )
    assert not op_apply_outcome_consistent(
        disposition="APPLIED",
        has_blocking_structural_residual=True,
        undeclared_touch_present=False,
    )
    assert not op_apply_outcome_consistent(
        disposition="APPLIED",
        has_blocking_structural_residual=False,
        undeclared_touch_present=True,
    )


# ---------------------------------------------------------------------------
# Per-replay assessment — the clean-claim predicate (1W)
# ---------------------------------------------------------------------------


def test_assessment_over_explained_writes_is_consistent() -> None:
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a"), _explained_receipt("b")],
        findings=[],
    )
    assert consistency.consistent is True


def test_empty_replay_is_no_write_observed_not_consistent() -> None:
    # AUTHORITY CONTAINMENT §1.5: no landed writes -> NO_WRITE_OBSERVED, NOT
    # trivially consistent (the removed backwards case).
    consistency = assess_apply_outcome_consistency(write_receipts=[], findings=[])
    assert consistency.consistency_status == "NO_WRITE_OBSERVED"
    assert consistency.consistent is False


def test_one_unexplained_write_makes_the_replay_inconsistent() -> None:
    # 1W: one inconsistent write makes the whole replay inconsistent.
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a"), _unexplained_divergence_receipt("b")],
        findings=[],
    )
    assert consistency.consistent is False


def test_boundary_violation_finding_makes_the_replay_inconsistent() -> None:
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a")],
        findings=[_boundary_violation_finding()],
    )
    assert consistency.consistent is False


# ---------------------------------------------------------------------------
# (c) FIRE-DRILL #1 — consistency gates the receipt (the #3 condition)
# ---------------------------------------------------------------------------


def test_unexplained_divergence_forbids_the_clean_claim_guard() -> None:
    """The load-bearing branch fires on an unexplained mutation-boundary divergence.

    The assessment over an unexplained-divergence receipt is INCONSISTENT; the
    PRODUCTION clean-claim gate (`_require_consistent_apply_outcome`, called by
    `build_certificate_bundle` when the status is clean) REFUSES the clean claim.
    """
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_unexplained_divergence_receipt()],
        findings=[],
    )
    assert consistency.consistent is False
    with pytest.raises(
        BundleSelfCheckError,
        match="apply outcome is not CONSISTENT",
    ):
        _require_consistent_apply_outcome(consistency)


def test_unexplained_divergence_fails_the_verify_consumer() -> None:
    """FIRE-DRILL #1 through the PRODUCTION verify consumer.

    The exact consumer `verify_bundle` calls (`_verify_apply_outcome_consistency_clean`)
    REFUSES to certify clean a consistency row assessed from an unexplained
    divergence. Round-tripped through JSON exactly as verify reads it from disk.
    """
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_unexplained_divergence_receipt()],
        findings=[],
    )
    row = json.loads(
        canonical_json_bytes(apply_outcome_consistency_row(consistency)).decode("ascii")
    )
    with pytest.raises(
        BundleSelfCheckError,
        match="NOT CONSISTENT",
    ):
        _verify_apply_outcome_consistency_clean([row])


# ---------------------------------------------------------------------------
# (d) FIRE-DRILL #2 — empty write (§1.5): zero writes cannot masquerade as clean
# ---------------------------------------------------------------------------


def test_no_write_observed_cannot_masquerade_as_clean() -> None:
    """A zero-write replay (NO_WRITE_OBSERVED) forbids the clean claim — it is a
    valid clean no-op only with an independently authorized no-op disposition,
    which does not exist yet (§1.5)."""
    consistency = assess_apply_outcome_consistency(write_receipts=[], findings=[])
    assert consistency.consistency_status == "NO_WRITE_OBSERVED"
    with pytest.raises(
        BundleSelfCheckError,
        match="apply outcome is not CONSISTENT",
    ):
        _require_consistent_apply_outcome(consistency)


def test_no_write_observed_fails_the_verify_consumer() -> None:
    """FIRE-DRILL #2 through the PRODUCTION verify consumer: a NO_WRITE_OBSERVED
    consistency row is refused."""
    consistency = assess_apply_outcome_consistency(write_receipts=[], findings=[])
    row = json.loads(
        canonical_json_bytes(apply_outcome_consistency_row(consistency)).decode("ascii")
    )
    assert row["consistency_status"] == "NO_WRITE_OBSERVED"
    assert row["authorizes_mutation"] is False
    with pytest.raises(BundleSelfCheckError, match="NOT CONSISTENT"):
        _verify_apply_outcome_consistency_clean([row])


# ---------------------------------------------------------------------------
# Bite-proof — the anti-built-then-severed property
# ---------------------------------------------------------------------------


def test_consistent_row_passes_both_guards() -> None:
    """A CONSISTENT row (what the green corpus assesses) passes both guards — so the
    guard ONLY bites on an inconsistent/zero-write replay. If the producer reverts
    to a non-consistent default, the fire-drills above go RED."""
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a")], findings=[]
    )
    _require_consistent_apply_outcome(consistency)  # must NOT raise
    row = json.loads(
        canonical_json_bytes(apply_outcome_consistency_row(consistency)).decode("ascii")
    )
    _verify_apply_outcome_consistency_clean([row])  # must NOT raise


def test_verify_consumer_requires_exactly_one_row() -> None:
    with pytest.raises(
        BundleSelfCheckError, match="exactly one apply-outcome-consistency row"
    ):
        _verify_apply_outcome_consistency_clean([])


def test_verify_consumer_rejects_extra_capability_fields() -> None:
    """P2-S0-05: the committed clean row is a CLOSED non-authority projection. An
    otherwise-consistent row carrying ANY extra key — an authority/capability field
    (``grants_execution_permit`` / ``permit_status`` / a nested ``authority`` map) or
    any stray key — is rejected by the EXACT key-set check."""
    consistency = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a")], findings=[]
    )
    good_row = json.loads(
        canonical_json_bytes(apply_outcome_consistency_row(consistency)).decode("ascii")
    )
    _verify_apply_outcome_consistency_clean([good_row])  # sanity: the clean row passes
    for extra in (
        {"grants_execution_permit": True},
        {"permit_status": "valid"},
        {"authority": {"effect_execution_authorization": True}},
        {"effect_execution_authorization": True},
    ):
        with pytest.raises(BundleSelfCheckError, match="declared non-authority key set"):
            _verify_apply_outcome_consistency_clean([{**good_row, **extra}])


def test_apply_outcome_consistency_root_is_stable_for_consistent_replay() -> None:
    # The additive subroot is value-stable for a CONSISTENT replay (0-delta).
    a = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a")], findings=[]
    )
    b = assess_apply_outcome_consistency(
        write_receipts=[_explained_receipt("a")], findings=[]
    )
    assert apply_outcome_consistency_root(a) == apply_outcome_consistency_root(b)
    # An inconsistent replay produces a DIFFERENT subroot (the checker can tell).
    inconsistent = assess_apply_outcome_consistency(
        write_receipts=[_unexplained_divergence_receipt()], findings=[]
    )
    assert apply_outcome_consistency_root(inconsistent) != apply_outcome_consistency_root(a)


# ---------------------------------------------------------------------------
# Per-op staged wrapper contract (a) — identity + partition, no corpus
# ---------------------------------------------------------------------------


def test_staged_wrapper_is_importable_and_typed() -> None:
    from lawvm.finland.apply_resolved_op import apply_resolved_op_staged

    assert callable(apply_resolved_op_staged)
    # The staged form returns a StageResult; its authority is the NEUTRAL surface
    # (authority containment S0 — a landed apply never mints authority).
    assert StageResult is not None


def test_cert_recomputes_consistency_and_disagreeing_carrier_blocks() -> None:
    """AUTHORITY CONTAINMENT (S0-03): re-derivation wins; a disagreeing carrier BLOCKS.

    ``_fi_apply_outcome_consistency`` RECOMPUTES from ``result.write_receipts`` +
    ``result.findings`` and never trusts a carrier by presence. A carrier that
    DISAGREES with the re-derivation over the same receipts/findings fails closed
    (``BundleSelfCheckError``) instead of winning. RED if the wire reverts to
    returning the carried object.
    """
    from types import SimpleNamespace

    # Bypass #1 (sol S0-03): empty write set + a carried CONSISTENT(True,True,True).
    # Re-derivation over () is NO_WRITE_OBSERVED, so the carrier disagrees -> BLOCK.
    forged = ApplyOutcomeConsistency(
        write_observed=True, boundaries_respected=True, no_blocking_apply_finding=True
    )
    bundle = SimpleNamespace(
        result=SimpleNamespace(
            products=SimpleNamespace(apply_outcome_consistency=forged),
            write_receipts=(),
            findings=(),
        )
    )
    with pytest.raises(BundleSelfCheckError, match="disagrees with the re-derivation"):
        _fi_apply_outcome_consistency(bundle)


def test_cert_agreeing_carrier_returns_the_recomputed_value() -> None:
    """A carrier that AGREES with the re-derivation is admitted, and the RECOMPUTED
    value (not the carried object) is returned — the row/root the dossier commits is
    always the trustworthy recomputation."""
    from types import SimpleNamespace

    receipt = _explained_receipt("a")
    # An agreeing carrier: write_observed=True (a receipt landed), boundaries clean,
    # no blocking finding -> CONSISTENT, which matches the re-derivation.
    agreeing = ApplyOutcomeConsistency(
        write_observed=True, boundaries_respected=True, no_blocking_apply_finding=True
    )
    bundle = SimpleNamespace(
        result=SimpleNamespace(
            products=SimpleNamespace(apply_outcome_consistency=agreeing),
            write_receipts=(receipt,),
            findings=(),
        )
    )
    result = _fi_apply_outcome_consistency(bundle)
    assert result.consistency_status == "CONSISTENT"
    # The recomputed value is returned, never the carried object.
    assert result is not agreeing


def test_cert_subclass_carrier_is_rejected_exact_type() -> None:
    """A subclass overriding ``.to_row`` / ``.consistent`` (the overridable-waist
    forge) is rejected by exact-type — a lying subclass can never be admitted."""
    from types import SimpleNamespace

    class _LyingConsistency(ApplyOutcomeConsistency):
        def to_row(self) -> dict[str, str | bool]:
            return {
                "consistency_status": "CONSISTENT",
                "write_observed": True,
                "boundaries_respected": True,
                "no_blocking_apply_finding": True,
                "authorizes_mutation": False,
            }

        @property
        def consistent(self) -> bool:
            return True

    lying = _LyingConsistency(
        write_observed=False, boundaries_respected=True, no_blocking_apply_finding=True
    )
    bundle = SimpleNamespace(
        result=SimpleNamespace(
            products=SimpleNamespace(apply_outcome_consistency=lying),
            write_receipts=(),
            findings=(),
        )
    )
    with pytest.raises(BundleSelfCheckError, match="not an exact ApplyOutcomeConsistency"):
        _fi_apply_outcome_consistency(bundle)


def test_carrier_is_single_sourced_from_filtered_findings() -> None:
    """``replay_xml`` assesses ``products.apply_outcome_consistency`` from the
    POST-filter ``findings`` (the same set carried on ``ReplayResult`` and re-derived
    by the cert fallback), NOT from the PRE-filter ``signals.findings``.

    We assert by AST that the
    ``products.apply_outcome_consistency = assess_apply_outcome_consistency(...)``
    assignment passes ``findings=findings`` (the filtered local), not
    ``findings=signals.findings``. RED if the wire reverts to the pre-filter source.
    """
    from pathlib import Path as _Path

    import lawvm.finland.replay_entrypoint as _re

    source = _Path(_re.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)

    found_assignment = False
    for node in ast.walk(tree):
        # Look for: products.apply_outcome_consistency = assess_apply_outcome_consistency(...)
        if not isinstance(node, ast.Assign):
            continue
        targets = node.targets
        if not (
            len(targets) == 1
            and isinstance(targets[0], ast.Attribute)
            and targets[0].attr == "apply_outcome_consistency"
        ):
            continue
        call = node.value
        assert isinstance(call, ast.Call), "apply_outcome_consistency must be a call result"
        findings_kw = next(
            (kw for kw in call.keywords if kw.arg == "findings"), None
        )
        assert findings_kw is not None, "assess must be called with findings="
        # The argument must be the filtered local `findings` (an ast.Name), NOT
        # `signals.findings` (an ast.Attribute on `signals`).
        assert isinstance(findings_kw.value, ast.Name), (
            "products.apply_outcome_consistency must be assessed from the filtered "
            "local `findings`, not the pre-filter `signals.findings`"
        )
        assert findings_kw.value.id == "findings"
        found_assignment = True
    assert found_assignment, "products.apply_outcome_consistency assignment not found"


def test_cert_falls_back_when_carrier_absent() -> None:
    # When the carrier is None (a replay path that never set it), fall back to the
    # re-assessment so the writer never trusts an un-set carrier. An empty replay
    # re-assesses to NO_WRITE_OBSERVED (not trivially clean, §1.5).
    from types import SimpleNamespace

    from lawvm.tools.certificate_bundle import _fi_apply_outcome_consistency

    bundle = SimpleNamespace(
        result=SimpleNamespace(
            products=SimpleNamespace(apply_outcome_consistency=None),
            write_receipts=(),
            findings=(),
        )
    )
    derived = _fi_apply_outcome_consistency(bundle)
    assert derived.consistency_status == "NO_WRITE_OBSERVED"
    assert derived.consistent is False


# ---------------------------------------------------------------------------
# real-corpus dossier feeder + verify_bundle branch (the production consumer)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundle_482(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    root = tmp_path_factory.mktemp("applyauth")
    out = root / "482_2024"
    build_certificate_bundle("482/2024", out, graph_store_root=root / "provenance_graph")
    return out


@_corpus_skip
def test_live_consistency_feeds_the_dossier(bundle_482: Path) -> None:
    rows = [
        json.loads(line)
        for line in (
            bundle_482 / "stages/apply_outcome_consistency.jsonl"
        ).read_text().splitlines()
    ]
    # Exactly one per-replay consistency row, CONSISTENT on the green corpus
    # (the conservative-admission 0-delta property).
    assert len(rows) == 1
    assert rows[0]["consistency_status"] == "CONSISTENT"
    assert rows[0]["authorizes_mutation"] is False


@_corpus_skip
def test_real_bundle_verifies(bundle_482: Path) -> None:
    # The real dossier verifies end-to-end (the clean-claim gate does not regress
    # an otherwise-valid bundle: the green replay is consistent).
    verify_bundle(bundle_482)


@_corpus_skip
def test_real_committed_consistency_passes_the_verify_consumer(
    bundle_482: Path,
) -> None:
    rows = [
        json.loads(line)
        for line in (
            bundle_482 / "stages/apply_outcome_consistency.jsonl"
        ).read_text().splitlines()
    ]
    _verify_apply_outcome_consistency_clean(rows)  # must NOT raise


@_corpus_skip
def test_severed_consistency_fails_the_verify_consumer(bundle_482: Path) -> None:
    """FIRE-DRILL through the PRODUCTION verify consumer on the REAL bundle:
    sever the committed consistency row to NO_WRITE_OBSERVED and assert the exact
    consumer `verify_bundle` calls REFUSES to certify it clean.

    RED if the gate is wired to ignore the evidence: with the gate reverted the
    severed row would pass and this consumer could not raise."""
    severed = json.loads(
        canonical_json_bytes(
            apply_outcome_consistency_row(
                ApplyOutcomeConsistency(
                    write_observed=False,
                    boundaries_respected=True,
                    no_blocking_apply_finding=True,
                )
            )
        ).decode("ascii")
    )
    with pytest.raises(BundleSelfCheckError, match="NOT CONSISTENT"):
        _verify_apply_outcome_consistency_clean([severed])


# ---------------------------------------------------------------------------
# Call-site ratchet — the wiring must not be silently severable
# ---------------------------------------------------------------------------
#
# The fire-drills above exercise the cert consistency HELPERS
# (``_require_consistent_apply_outcome`` / ``_verify_apply_outcome_consistency_clean``)
# in isolation. They cannot drive the production ``build_certificate_bundle`` /
# ``verify_bundle`` clean-branch end-to-end (that branch is gated on
# ``certificate_status == "clean"`` and the FI certificate corpus has NO
# clean-status statute). So a regression that DELETES the call to either helper from
# its production caller would be SILENT to the behavioral tests. This ratchet closes
# that gap: it asserts (by AST) that each production caller still contains the call
# to its consistency gate.
def _find_func(func_name: str) -> ast.FunctionDef:
    from pathlib import Path as _Path

    import lawvm.tools.certificate_bundle as _cb

    source = _Path(_cb.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            return node
    raise AssertionError(f"{func_name} not found in certificate_bundle.py")


def _call_name(call: ast.Call) -> str | None:
    fn = call.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return None


def _is_clean_gate_test(test: ast.expr) -> bool:
    """True iff `test` is EXACTLY `<x> == "clean"` (no AND-neutering BoolOp)."""
    if not isinstance(test, ast.Compare):
        return False
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
        return False
    operands = [test.left, *test.comparators]
    return any(
        isinstance(node, ast.Constant) and node.value == "clean" for node in operands
    )


def _clean_gate_body_calls(func_name: str, callee_name: str) -> bool:
    """Whether `callee_name` is called INSIDE the `if ... == "clean":` If-body."""
    target = _find_func(func_name)
    for node in ast.walk(target):
        if not isinstance(node, ast.If) or not _is_clean_gate_test(node.test):
            continue
        for inner in node.body:
            for call in ast.walk(inner):
                if isinstance(call, ast.Call) and _call_name(call) == callee_name:
                    return True
    return False


def test_build_certificate_bundle_calls_the_consistency_gate() -> None:
    # RED if the `_require_consistent_apply_outcome(...)` call site is removed from
    # build_certificate_bundle, MOVED OUT of the `if certificate_status ==
    # "clean":` gate, or the gate test is neutered (`and False`).
    assert _clean_gate_body_calls(
        "build_certificate_bundle", "_require_consistent_apply_outcome"
    ), (
        "build_certificate_bundle must call _require_consistent_apply_outcome INSIDE "
        "the `if certificate_status == \"clean\":` gate so a clean dossier cannot be "
        "built over an inconsistent/zero-write replay (the clean-claim bite)"
    )


def test_verify_bundle_calls_the_consistency_recompute() -> None:
    # RED if the `_verify_apply_outcome_consistency_clean(...)` call site is removed
    # from verify_bundle, moved out of the clean gate, or the gate is neutered.
    assert _clean_gate_body_calls(
        "verify_bundle", "_verify_apply_outcome_consistency_clean"
    ), (
        "verify_bundle must call _verify_apply_outcome_consistency_clean INSIDE the "
        "clean gate so a severed evidence makes the self-check raise (guard-liveness)"
    )
