"""Tests for the FI apply-outcome CONSISTENCY EVIDENCE
(``lawvm.finland.apply_replay_authorization``).

AUTHORITY CONTAINMENT (S0). This module no longer mints authority from a landed
result; it emits an :class:`ApplyOutcomeConsistency` EVIDENCE object. Its tests
pin the consistency assessment precisely:

1. ``_receipt_boundary_authorized`` — per-receipt boundary check for a landed
   receipt with a resolver binding. With ``bound_target_path is None`` (a
   legacy / non-threaded op-level apply receipt), it passes by absence of a
   binding. With a BOUND target, it passes iff ``divergence_explained``
   (bound==landed, or a named recovery/migration/fallback rule explains it).
2. ``assess_apply_outcome_consistency`` — the per-replay assessment
   (``write_observed`` AND every landed receipt within its boundary AND the
   ``no_blocking_apply_finding`` conjunct). CRITICAL: an EMPTY write set is
   ``NO_WRITE_OBSERVED`` (NOT trivially consistent) — the backwards case §1.5.
"""

from __future__ import annotations

from lawvm.core.phase_result import Finding
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_replay_authorization import (
    APPLY_BOUNDARY_VIOLATION_FINDING_CODE,
    _receipt_boundary_authorized,
    assess_apply_outcome_consistency,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _receipt(
    *,
    op_id: str = "op",
    bound_target_path: tuple[tuple[str, str], ...] | None = None,
    landed_primary_path: tuple[tuple[str, str], ...] | None = None,
    recovery_rule_ids: tuple[str, ...] = (),
    migration_rule_ids: tuple[str, ...] = (),
    fallback_rule_ids: tuple[str, ...] = (),
) -> WriteReceipt:
    """Build a minimal receipt covering bound/landed + named-rule fields."""
    return WriteReceipt(
        op_id=op_id,
        helper="test",
        action="replace",
        bound_target_path=bound_target_path,
        landed_primary_path=landed_primary_path,
        replaced_paths=((landed_primary_path,) if landed_primary_path else ()),
        recovery_rule_ids=recovery_rule_ids,
        migration_rule_ids=migration_rule_ids,
        fallback_rule_ids=fallback_rule_ids,
    )


def _boundary_violation_finding(op_id: str = "op") -> Finding:
    """A blocking REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET finding."""
    return Finding(
        kind=APPLY_BOUNDARY_VIOLATION_FINDING_CODE,
        role="violation",
        stage="apply",
        blocking=True,
        source_statute="2020/1",
        detail={"op_id": op_id, "message": "boundary touch for tests"},
    )


# ---------------------------------------------------------------------------
# _receipt_boundary_authorized
# ---------------------------------------------------------------------------


def test_receipt_boundary_authorized_none_bound_authorizes_by_absence() -> None:
    """A receipt with no resolver binding (``bound_target_path is None``)
    has no divergence to explain and authorizes (today's production op-level
    apply receipt)."""
    receipt = _receipt(
        bound_target_path=None,
        landed_primary_path=(("section", "1"),),
    )
    assert _receipt_boundary_authorized(receipt) is True


def test_receipt_boundary_authorized_bound_equals_landed() -> None:
    """A receipt whose bound target matches its landed path authorizes."""
    receipt = _receipt(
        bound_target_path=(("section", "5"),),
        landed_primary_path=(("section", "5"),),
    )
    assert _receipt_boundary_authorized(receipt) is True


def test_receipt_boundary_authorized_unexplained_divergence_returns_false() -> None:
    """A bound target that DIVERGED from the landed path with NO named rule
    is an UNEXPLAINED mutation-boundary divergence (§1.0). This is the
    fire-drill behavior the §2.9 production-liveness test will assert when
    the bound_target_path threading lands (see module docstring): a
    boundary-violating receipt must authoritatively refuse authorization.
    """
    receipt = _receipt(
        bound_target_path=(("section", "5"),),
        landed_primary_path=(("section", "6"),),
    )
    assert _receipt_boundary_authorized(receipt) is False


def test_receipt_boundary_authorized_explained_divergence_returns_true() -> None:
    """A bound target that diverged but carries a named recovery/migration/
    fallback rule authorizes (the section-relabel/move pattern uses
    migration_rule_ids)."""
    receipt = _receipt(
        bound_target_path=(("section", "5"),),
        landed_primary_path=(("section", "5a"),),
        migration_rule_ids=("section_relabel_renumber",),
    )
    assert _receipt_boundary_authorized(receipt) is True


# ---------------------------------------------------------------------------
# assess_apply_outcome_consistency
# ---------------------------------------------------------------------------


def test_assess_empty_write_set_is_no_write_observed_not_consistent() -> None:
    """AUTHORITY CONTAINMENT §1.5: an empty replay (no landed writes) is
    NO_WRITE_OBSERVED — NOT trivially consistent. The old aggregate treated the
    empty AND as authorized; that backwards case is removed. A zero-write replay
    is a clean no-op only with an independently authorized no-op disposition."""
    evidence = assess_apply_outcome_consistency(write_receipts=(), findings=())
    assert evidence.write_observed is False
    assert evidence.consistency_status == "NO_WRITE_OBSERVED"
    assert evidence.consistent is False
    assert evidence.authorizes_mutation is False


def test_assess_none_bound_receipt_is_consistent() -> None:
    """Today's production op-level apply receipt (bound=None) is CONSISTENT:
    a write was observed, the receipt boundary arm is vacuous, and
    no_blocking_apply_finding is clean."""
    receipt = _receipt(
        bound_target_path=None,
        landed_primary_path=(("section", "1"),),
    )
    evidence = assess_apply_outcome_consistency(write_receipts=(receipt,), findings=())
    assert evidence.write_observed is True
    assert evidence.consistency_status == "CONSISTENT"
    assert evidence.consistent is True


def test_assess_inconsistent_on_boundary_finding() -> None:
    """The orthogonal ``no_blocking_apply_finding`` conjunct: a blocking
    REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET finding makes the outcome
    INCONSISTENT (this is the load-bearing arm today, per the HONESTY NOTE
    in `_receipt_boundary_authorized`)."""
    receipt = _receipt(
        bound_target_path=None,
        landed_primary_path=(("section", "1"),),
    )
    finding = _boundary_violation_finding()
    evidence = assess_apply_outcome_consistency(
        write_receipts=(receipt,), findings=(finding,)
    )
    assert evidence.no_blocking_apply_finding is False
    assert evidence.consistency_status == "INCONSISTENT"
    assert evidence.consistent is False


def test_assess_landed_apply_failed_is_not_consistent_from_disposition_alone() -> None:
    """P2-S0-02 pin: a landed APPLY_FAILED write with a CLEAN receipt and an EMPTY
    finding sequence is NOT CONSISTENT — from the disposition input ALONE. The
    aggregate consumes per-landed-write dispositions structurally, so it does not
    rely solely on a side-channel blocking finding."""
    clean_receipt = _receipt(
        bound_target_path=None,
        landed_primary_path=(("section", "1"),),
    )
    evidence = assess_apply_outcome_consistency(
        write_receipts=(clean_receipt,),
        findings=(),  # EMPTY findings — the disposition is the only signal
        landed_write_dispositions=("APPLY_FAILED",),
    )
    # The clean-receipt / no-finding conjuncts are True; only the disposition is bad.
    assert evidence.boundaries_respected is True
    assert evidence.no_blocking_apply_finding is True
    assert evidence.all_landed_writes_applied is False
    assert evidence.consistency_status == "INCONSISTENT"
    assert evidence.consistent is False


def test_landed_non_applied_write_dispositions_reads_firewall_findings() -> None:
    """P2-S0-02: the disposition helper reads the landed-non-APPLIED firewall
    findings (which carry a ``disposition`` detail) and excludes the undeclared-touch
    firewall (same code, no disposition detail)."""
    from lawvm.finland.apply_replay_authorization import (
        WRITE_RECEIPT_VIOLATION_FINDING_CODE,
        landed_non_applied_write_dispositions,
    )

    landed_failed = Finding(
        kind=WRITE_RECEIPT_VIOLATION_FINDING_CODE,
        role="violation",
        stage="apply",
        blocking=True,
        detail={"op_id": "o1", "disposition": "APPLY_FAILED"},
    )
    undeclared_touch = Finding(
        kind=WRITE_RECEIPT_VIOLATION_FINDING_CODE,
        role="violation",
        stage="apply",
        blocking=True,
        detail={"op_id": "o2"},  # no disposition -> landed op was APPLIED
    )
    dispositions = landed_non_applied_write_dispositions(
        (landed_failed, undeclared_touch)
    )
    assert dispositions == ("APPLY_FAILED",)
    # Feeding it into the aggregate makes the outcome NOT CONSISTENT.
    clean_receipt = _receipt(bound_target_path=None, landed_primary_path=(("section", "1"),))
    evidence = assess_apply_outcome_consistency(
        write_receipts=(clean_receipt,),
        findings=(),
        landed_write_dispositions=dispositions,
    )
    assert evidence.consistency_status == "INCONSISTENT"


def test_assess_inconsistent_on_unexplained_divergence_receipt() -> None:
    """An unexplained bound→landed divergence on a CONSTRUCTED receipt makes the
    outcome INCONSISTENT via the `_receipt_boundary_authorized` arm."""
    receipt = _receipt(
        bound_target_path=(("section", "5"),),
        landed_primary_path=(("section", "6"),),
    )
    evidence = assess_apply_outcome_consistency(write_receipts=(receipt,), findings=())
    assert evidence.boundaries_respected is False
    assert evidence.consistency_status == "INCONSISTENT"
    assert evidence.consistent is False
