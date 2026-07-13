"""Contract tests for the PURE sentinel-state dual-application interpreter (roadmap T3.2).

The "wrong op, same final text" defense (:mod:`lawvm.core.op_dual_apply`): two ops that a
source and a reference lowering INDEPENDENTLY produced are equivalent ONLY when a dual
sentinel-application reaches an identical final state AND an identical mutation receipt. A
matching rendered fragment is NOT enough. Pure — stdlib only, no engine, no floats.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lawvm.core.op_dual_apply import (
    SUPPORTED_ACTIONS,
    AppliedOp,
    ResidualOutcome,
    apply_supported_op,
    dual_apply_equivalent,
)

_SRC = "src_lowering@b1"
_REF = "ref_lowering@b1"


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


# --------------------------------------------------------------------------- #
# Positive: two independent lowerings that agree.                             #
# --------------------------------------------------------------------------- #


class TestEquivalent:
    def test_identical_replace_is_equivalent(self) -> None:
        r = dual_apply_equivalent(_src("replace", "s/5", "body"), _ref("replace", "s/5", "body"))
        assert r.equivalent is True
        assert r.residual_code is None
        assert r.independently_lowered is True
        assert r.source_result_digest == r.reference_result_digest

    def test_identical_insert_is_equivalent(self) -> None:
        r = dual_apply_equivalent(_src("insert", "s/7", "body"), _ref("insert", "s/7", "body"))
        assert r.equivalent is True

    def test_identical_repeal_is_equivalent(self) -> None:
        r = dual_apply_equivalent(_src("repeal", "s/9", None), _ref("repeal", "s/9", None))
        assert r.equivalent is True
        assert r.residual_code is None


# --------------------------------------------------------------------------- #
# Nearest-wrong: same final fragment, DIFFERENT operation — must NOT certify.  #
# --------------------------------------------------------------------------- #


class TestNearestWrong:
    def test_insert_vs_replace_same_payload_disagrees_on_receipt(self) -> None:
        # Same target + same final payload, but insert (empty→present) vs replace
        # (occupied→present): the FINAL STATE is equal, only the RECEIPT differs.
        r = dual_apply_equivalent(_src("replace", "s/5", "X"), _ref("insert", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "mutation_receipt_disagreement"
        assert r.source_result_digest != r.reference_result_digest

    def test_wrong_target_same_fragment_disagrees_on_state(self) -> None:
        r = dual_apply_equivalent(_src("replace", "s/5", "X"), _ref("replace", "s/6", "X"))
        assert r.equivalent is False
        assert r.residual_code == "final_state_disagreement"

    def test_repeal_vs_replace_disagrees_on_state(self) -> None:
        r = dual_apply_equivalent(_src("repeal", "s/5", None), _ref("replace", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "final_state_disagreement"

    def test_payload_difference_disagrees(self) -> None:
        # The pure applier is byte-exact (the fold quotient is applied upstream): a genuine
        # payload difference makes the states differ.
        r = dual_apply_equivalent(_src("replace", "s/5", "X"), _ref("replace", "s/5", "Y"))
        assert r.equivalent is False
        assert r.residual_code == "final_state_disagreement"


# --------------------------------------------------------------------------- #
# Independence + malformed inputs.                                            #
# --------------------------------------------------------------------------- #


class TestGuards:
    def test_same_lowering_id_is_not_independently_lowered(self) -> None:
        # Two ops from the SAME declared lowering are ONE path, not two.
        r = dual_apply_equivalent(_src("replace", "s/5", "X"), _src("replace", "s/5", "X"))
        assert r.equivalent is True  # they still agree structurally...
        assert r.independently_lowered is False  # ...but the pair is not independent

    def test_unsupported_action_is_residual(self) -> None:
        r = dual_apply_equivalent(_src("move", "s/5", "X"), _ref("move", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "unsupported_action"

    def test_missing_payload_is_residual(self) -> None:
        r = dual_apply_equivalent(_src("replace", "s/5", None), _ref("replace", "s/5", "X"))
        assert r.equivalent is False
        assert r.residual_code == "missing_payload"

    def test_repeal_carrying_payload_is_residual(self) -> None:
        r = dual_apply_equivalent(_src("repeal", "s/5", "body"), _ref("repeal", "s/5", None))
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
