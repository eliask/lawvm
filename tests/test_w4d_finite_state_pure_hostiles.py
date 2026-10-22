"""Pure synthetic W4D finite-state hostile minimizers (Lane V).

Identity-free hypothetical snapshots and incumbent core contract guards only.
Does not claim ``LegalStateProduced``, serving PIT completeness, or W4A–C
topology authority. Complements ``test_w4_topology_lab_pure_hostiles.py``.
"""

from dataclasses import dataclass
from enum import Enum
import pytest

from lawvm.core.ir import IRNode
from lawvm.core.occupancy import OccupancyClass, OccupancyPolicy
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import find_provisions_parent


class _ClosureOutcome(str, Enum):
    PRODUCED = "LegalStateProduced"
    WITHHELD = "LegalStateWithheld"
    UNAVAILABLE = "LegalStateUnavailable"
    CONTRADICTED = "LegalStateContradicted"


@dataclass(frozen=True, slots=True)
class _HypotheticalPartitionSnapshot:
    """Minimal identity-free V1 lab carrier (test-local, not ``src/`` API)."""

    declared_locus_universe: frozenset[str]
    positive_loci: frozenset[str]
    negative_loci: frozenset[str]


def _check_partition_closure(snapshot: _HypotheticalPartitionSnapshot) -> _ClosureOutcome:
    overlap = snapshot.positive_loci & snapshot.negative_loci
    if overlap:
        return _ClosureOutcome.CONTRADICTED
    orphan_positive = snapshot.positive_loci - snapshot.declared_locus_universe
    orphan_negative = snapshot.negative_loci - snapshot.declared_locus_universe
    if orphan_positive or orphan_negative:
        return _ClosureOutcome.CONTRADICTED
    covered = snapshot.positive_loci | snapshot.negative_loci
    if covered != snapshot.declared_locus_universe:
        return _ClosureOutcome.WITHHELD
    return _ClosureOutcome.PRODUCED


def _provisions_wrapper(*children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "statuteProvisionsWrapper"},
        children=children,
    )


def test_w4d_state_syn_partition_gap_withholds() -> None:
    """W4D-STATE-SYN-partition-gap: missing negative for one declared locus."""
    snap = _HypotheticalPartitionSnapshot(
        declared_locus_universe=frozenset({"body:section:1", "body:section:2"}),
        positive_loci=frozenset({"body:section:1"}),
        negative_loci=frozenset(),
    )
    assert _check_partition_closure(snap) is _ClosureOutcome.WITHHELD


def test_w4d_state_syn_overlapping_positive_negative_contradicted() -> None:
    """W4D-STATE-SYN-double-claim: one locus cannot be both positive and negative."""
    locus = "body:section:1"
    snap = _HypotheticalPartitionSnapshot(
        declared_locus_universe=frozenset({locus}),
        positive_loci=frozenset({locus}),
        negative_loci=frozenset({locus}),
    )
    assert _check_partition_closure(snap) is _ClosureOutcome.CONTRADICTED


def test_w4d_topo_ok_state_fail_wrapper_tree_passes_parent_partition_fails() -> None:
    """W4D-TOPO-OK-STATE-FAIL: geometry helper ok; finite partition does not close."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _provisions_wrapper(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="operative one"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="operative two"),
            ),
        ),
    )
    assert find_provisions_parent(body) == (("hcontainer", ""),)

    snap = _HypotheticalPartitionSnapshot(
        declared_locus_universe=frozenset({"body:section:1", "body:section:2"}),
        positive_loci=frozenset({"body:section:1"}),
        negative_loci=frozenset(),
    )
    assert _check_partition_closure(snap) is _ClosureOutcome.WITHHELD


def test_occ_policy_syn_primary_must_subset_allowed() -> None:
    """OCC-POLICY-SYN: policy shape guard is independent of topology helpers."""
    with pytest.raises(ValueError, match="primary_expected_from must be a subset"):
        OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.SUBSTANTIVE}),
            allowed_from=frozenset({OccupancyClass.ABSENT}),
            result=OccupancyClass.SUBSTANTIVE,
        )


def test_w4d_state_syn_orphan_positive_outside_universe() -> None:
    """W4D-STATE-SYN-orphan-positive: positive key outside declared universe."""
    snap = _HypotheticalPartitionSnapshot(
        declared_locus_universe=frozenset({"body:section:1"}),
        positive_loci=frozenset({"body:section:1", "body:section:orphan"}),
        negative_loci=frozenset(),
    )
    assert _check_partition_closure(snap) is _ClosureOutcome.CONTRADICTED
