"""Unit falsifiers for ProofObligationCoverage map freezing (deep-ownership)."""

from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.proof_obligations import (
    PROOF_OBLIGATION_BLOCKED,
    ProofObligationCoverage,
)


def _coverage(**kwargs: Any) -> ProofObligationCoverage:
    base = {
        "scope_id": "scope:1",
        "phase": "typed_elaboration",
        "rule_id": "test_proof_boundary",
        "reason": "bounded proof boundary",
        "proof_status": PROOF_OBLIGATION_BLOCKED,
        "missing_proofs": ("mutation_boundary_proof",),
    }
    base.update(kwargs)
    return ProofObligationCoverage(**cast(Any, base))


def test_proof_obligation_map_defaults_are_frozen_dicts() -> None:
    coverage = _coverage()
    assert type(coverage.blocker_counts) is FrozenDict
    assert coverage.blocker_counts == FrozenDict()
    assert type(coverage.detail) is FrozenDict
    assert coverage.detail == FrozenDict()


def test_proof_obligation_maps_survive_caller_dict_mutation_after_construct() -> None:
    caller_blockers = {"mutation_boundary_proof": 1}
    caller_detail: dict[str, object] = {"witness": "source"}
    coverage = _coverage(
        blocker_counts=cast(Any, caller_blockers),
        detail=cast(Any, caller_detail),
    )
    expected_blockers = dict(coverage.blocker_counts)
    expected_detail = dict(coverage.detail)
    caller_blockers["mutation_boundary_proof"] = 99
    caller_blockers["injected"] = 1
    caller_detail["witness"] = "mutated"
    caller_detail["injected"] = True
    assert dict(coverage.blocker_counts) == expected_blockers
    assert dict(coverage.detail) == expected_detail
    assert isinstance(coverage.blocker_counts, FrozenDict)
    assert isinstance(coverage.detail, FrozenDict)


def test_proof_obligation_map_nested_mutation_is_blocked() -> None:
    coverage = _coverage(
        blocker_counts={"mutation_boundary_proof": 1},
        detail={"witness": "source"},
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.blocker_counts)["mutation_boundary_proof"] = 2
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, coverage.detail)["witness"] = "mutated"
