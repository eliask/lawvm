"""Contract tests for the PURE sentinel-state dual-application interpreter (roadmap T3.2).

The "wrong op, same final text" defense (:mod:`lawvm.core.op_dual_apply`): two ops that a
source and a reference lowering INDEPENDENTLY produced are equivalent ONLY when a dual
sentinel-application reaches an identical final state AND an identical mutation receipt. A
matching rendered fragment is NOT enough. Pure — stdlib + the typed-lineage predicate only, no
engine, no floats.

INDEPENDENCE IS BY LINEAGE (Sol §4.2): ``independently_lowered`` is decided by the TYPED
lineage-disjointness predicate over the two paths' declared engine-lineage component classes —
NOT by comparing two ``lowering_id`` strings. The guard tests below pin that a shared component
is NOT independent even when the id strings differ (the bug being fixed).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lawvm.core.lowering_lineage import (
    LineageComponent,
    LineageComponentKind,
    LineageDependent,
    LineageIndependent,
    LoweringLineage,
)
from lawvm.core.op_dual_apply import (
    SUPPORTED_ACTIONS,
    AppliedOp,
    ResidualOutcome,
    apply_supported_op,
    dual_apply_equivalent,
)

_SRC = "src_lowering@b1"
_REF = "ref_lowering@b1"


def _lineage(label: str, acquisition: str, lowering: str) -> LoweringLineage:
    return LoweringLineage(
        path_label=label,
        components=frozenset(
            {
                LineageComponent(LineageComponentKind.ACQUISITION_ENGINE, acquisition),
                LineageComponent(LineageComponentKind.LOWERING_ENGINE, lowering),
            }
        ),
    )


#: Two DISJOINT lineages (no shared acquisition/lowering component) — genuinely independent.
_SRC_LINEAGE = _lineage("src_path", "engine:acq_source", "lowerer:grammar_source")
_REF_LINEAGE = _lineage("ref_path", "engine:acq_reference", "lowerer:grammar_reference")


@dataclass(frozen=True, slots=True)
class _Op:
    """A minimal structural op satisfying the ``SupportedOp`` protocol."""

    action: str
    target: str
    payload: Optional[str]
    lowering_id: str


def _src(action: str, target: str, payload: Optional[str]) -> _Op:
    return _Op(action, target, payload, _SRC)


def _ref(action: str, target: str, payload: Optional[str]) -> _Op:
    return _Op(action, target, payload, _REF)


def _equiv(
    src_op: _Op,
    ref_op: _Op,
    *,
    src_lineage: LoweringLineage = _SRC_LINEAGE,
    ref_lineage: LoweringLineage = _REF_LINEAGE,
):
    """dual_apply with the DISJOINT test lineages by default (the common independent case)."""
    return dual_apply_equivalent(
        src_op, ref_op, source_lineage=src_lineage, reference_lineage=ref_lineage
    )


# --------------------------------------------------------------------------- #
# Positive: two independent lowerings that agree.                             #
# --------------------------------------------------------------------------- #


class TestEquivalent:
    def test_identical_replace_is_equivalent(self) -> None:
        r = _equiv(_src("replace", "s/5", "body"), _ref("replace", "s/5", "body"))
        assert r.equivalent is True
        assert r.residual_code is None
        assert r.independently_lowered is True
        assert isinstance(r.independence_verdict, LineageIndependent)
        assert r.source_result_digest == r.reference_result_digest

    def test_identical_insert_is_equivalent(self) -> None:
        r = _equiv(_src("insert", "s/7", "body"), _ref("insert", "s/7", "body"))
        assert r.equivalent is True

    def test_identical_repeal_is_equivalent(self) -> None:
        r = _equiv(_src("repeal", "s/9", None), _ref("repeal", "s/9", None))
        assert r.equivalent is True
        assert r.residual_code is None


# --------------------------------------------------------------------------- #
# Nearest-wrong: same final fragment, DIFFERENT operation — must NOT certify.  #
# --------------------------------------------------------------------------- #


class TestNearestWrong:
    def test_insert_vs_replace_same_payload_disagrees_on_receipt(self) -> None:
        # Same target + same final payload, but insert (empty→present) vs replace
        # (occupied→present): the FINAL STATE is equal, only the RECEIPT differs.
        r = _equiv(_src("replace", "s/5", "X"), _ref("insert", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "mutation_receipt_disagreement"
        assert r.source_result_digest != r.reference_result_digest

    def test_wrong_target_same_fragment_disagrees_on_state(self) -> None:
        r = _equiv(_src("replace", "s/5", "X"), _ref("replace", "s/6", "X"))
        assert r.equivalent is False
        assert r.residual_code == "final_state_disagreement"

    def test_repeal_vs_replace_disagrees_on_state(self) -> None:
        r = _equiv(_src("repeal", "s/5", None), _ref("replace", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "final_state_disagreement"

    def test_payload_difference_disagrees(self) -> None:
        # The pure applier is byte-exact (the fold quotient is applied upstream): a genuine
        # payload difference makes the states differ.
        r = _equiv(_src("replace", "s/5", "X"), _ref("replace", "s/5", "Y"))
        assert r.equivalent is False
        assert r.residual_code == "final_state_disagreement"


# --------------------------------------------------------------------------- #
# Independence is by LINEAGE (Sol §4.2), not by the lowering_id string.        #
# --------------------------------------------------------------------------- #


class TestLineageIndependence:
    def test_shared_lineage_is_not_independently_lowered(self) -> None:
        # HONEST STRENGTHENING (was: two ops with the SAME lowering_id STRING). The pair is now
        # non-independent because the two paths share the SAME declared lineage — the id string is
        # no longer what decides it.
        r = _equiv(
            _src("replace", "s/5", "X"),
            _ref("replace", "s/5", "X"),
            src_lineage=_SRC_LINEAGE,
            ref_lineage=_SRC_LINEAGE,  # SAME lineage on both legs
        )
        assert r.equivalent is True  # they still agree structurally...
        assert r.independently_lowered is False  # ...but the pair is not independent by lineage
        assert isinstance(r.independence_verdict, LineageDependent)

    def test_different_lowering_id_but_shared_single_component_is_refused(self) -> None:
        # THE REGRESSION (the bug being fixed): the two ops carry DIFFERENT lowering_id strings,
        # AND their lineages differ in acquisition engine, but they SHARE the SAME single lowering
        # grammar. The old string inequality would call this independent; the typed predicate
        # REFUSES it, naming the shared component.
        shared_grammar = "lowerer:one_shared_grammar"
        src_lin = _lineage("path_a", "engine:acq_a", shared_grammar)
        ref_lin = _lineage("path_b", "engine:acq_b", shared_grammar)
        r = dual_apply_equivalent(
            _src("replace", "s/5", "X"),  # lowering_id == _SRC ...
            _ref("replace", "s/5", "X"),  # ... != _REF (strings DIFFER)
            source_lineage=src_lin,
            reference_lineage=ref_lin,
        )
        assert r.independently_lowered is False
        assert isinstance(r.independence_verdict, LineageDependent)
        assert r.independence_verdict.shared_components == (
            f"{LineageComponentKind.LOWERING_ENGINE.value}={shared_grammar}",
        )

    def test_disjoint_lineage_is_independently_lowered_regardless_of_id_string(self) -> None:
        # Even when BOTH ops carry the SAME lowering_id string, DISJOINT lineages make the pair
        # independent — independence is purely by lineage.
        same_id_op_a = _Op("replace", "s/5", "X", "identical@b1")
        same_id_op_b = _Op("replace", "s/5", "X", "identical@b1")
        r = _equiv(same_id_op_a, same_id_op_b)  # disjoint _SRC_LINEAGE vs _REF_LINEAGE
        assert r.independently_lowered is True
        assert isinstance(r.independence_verdict, LineageIndependent)


# --------------------------------------------------------------------------- #
# Malformed inputs.                                                           #
# --------------------------------------------------------------------------- #


class TestGuards:
    def test_unsupported_action_is_residual(self) -> None:
        r = _equiv(_src("move", "s/5", "X"), _ref("move", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "unsupported_action"

    def test_missing_payload_is_residual(self) -> None:
        r = _equiv(_src("replace", "s/5", None), _ref("replace", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "missing_payload"

    def test_repeal_carrying_payload_is_residual(self) -> None:
        r = _equiv(_src("repeal", "s/5", "body"), _ref("repeal", "s/5", None))
        assert r.equivalent is False
        assert r.residual_code == "repeal_carries_payload"

    def test_apply_supported_op_returns_code_for_unsupported(self) -> None:
        outcome = apply_supported_op(_src("relabel", "s/5", "X"))
        assert isinstance(outcome, ResidualOutcome)
        assert outcome.code == "unsupported_action"

    def test_supported_actions_are_the_declared_slice(self) -> None:
        assert set(SUPPORTED_ACTIONS) == {"replace", "insert", "repeal"}


class TestNoFloatsInHashedRecords:
    def test_receipt_and_state_carry_no_floats(self) -> None:
        applied = apply_supported_op(_src("replace", "s/5", "X"))
        assert isinstance(applied, AppliedOp)
        for value in (
            applied.receipt.action,
            applied.receipt.target,
            applied.receipt.precondition,
            applied.receipt.postcondition,
        ):
            assert isinstance(value, str)
        for t, p in applied.state.slots:
            assert isinstance(t, str) and isinstance(p, str)
