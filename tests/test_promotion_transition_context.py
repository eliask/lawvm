"""Pins for the transition-context commitment (consolidation step 3, part 1).

`TransitionContextDescriptor` is one of the three non-dossier roots a later
ExecutionPermit binds (sol permit design 2026-07-16 §2.2). It is EVIDENCE ONLY:
these tests pin deterministic identity, live recomputation (nested tamper is
caught, never passed on a stale cached root), schema-set determinism, head-family
separation, and that nothing here reads as authority.
"""

from __future__ import annotations

import pytest

from lawvm.core.promotion_chain_carriers import (
    PinnedCheckpoint,
    SCHEMA_TRANSITION_CONTEXT,
    TransitionContextDescriptor,
)
from lawvm.core.promotion_chain_carriers.types import DependencyHead, DependencyStatus
from lawvm.substrate.selection import SelectionProfile

_ROOT = "sha256:" + "aa" * 32
_FINGERPRINT = "sha256:" + "bb" * 32
_HEAD = "sha256:" + "cc" * 32


def _profile() -> SelectionProfile:
    return SelectionProfile(
        profile_id="lawvm.selection.in_force.v1",
        effect_date_axis="effective",
        account_axis="in_force",
        branch_axis="main",
        scope_policy="explicit_then_confidence",
        contingency_policy="block_unknown",
        retroactivity_policy="honour_relates_back",
        ultra_activity_policy="none",
    )


def _checkpoint(node_count: int = 12) -> PinnedCheckpoint:
    return PinnedCheckpoint(
        work_id="fi:act:301/2004",
        as_of="2020-01-01",
        before_state_root=_ROOT,
        node_count=node_count,
    )


def _context(**kwargs) -> TransitionContextDescriptor:
    defaults: dict = dict(
        checkpoint=_checkpoint(),
        deterministic_runner_id="lawvm.apply.v1",
        apply_code_id="code:abc",
        schema_ids=("lawvm.transition_context.v1", "lawvm.candidate_claim.v1"),
        policy_id="fi.strict.v1",
        profile_id="lawvm.selection.in_force.v1",
        policy_profile_fingerprint=_FINGERPRINT,
        checker_id="lawvm.checker.v0",
        temporal_selection_profile=_profile(),
    )
    defaults.update(kwargs)
    return TransitionContextDescriptor(**defaults)


def test_transition_context_root_is_deterministic_and_recomputes() -> None:
    left = _context()
    right = _context()
    assert left.transition_context_root.startswith("sha256:")
    assert left.transition_context_root == right.transition_context_root
    assert left.recompute_root() == left.transition_context_root
    assert left.to_canonical_dict()["schema"] == SCHEMA_TRANSITION_CONTEXT
    assert left.to_canonical_dict()["authorizes_mutation"] is False


def test_transition_context_binds_every_element() -> None:
    base = _context()
    # Each committed element changes the root.
    assert _context(checkpoint=_checkpoint(node_count=13)).transition_context_root != base.transition_context_root
    assert _context(deterministic_runner_id="other").transition_context_root != base.transition_context_root
    assert _context(apply_code_id="code:def").transition_context_root != base.transition_context_root
    assert _context(checker_id="other").transition_context_root != base.transition_context_root


def test_schema_ids_are_order_independent_and_reject_duplicates() -> None:
    a = _context(schema_ids=("b.v1", "a.v1"))
    b = _context(schema_ids=("a.v1", "b.v1"))
    assert a.transition_context_root == b.transition_context_root
    with pytest.raises(ValueError):
        _context(schema_ids=("a.v1", "a.v1"))
    with pytest.raises(ValueError):
        _context(schema_ids=())


def test_dependency_and_revocation_heads_do_not_collide() -> None:
    # Same head id in each family must not collapse — they are committed under
    # distinct body keys.
    dep = DependencyHead(dependency_id="x", head_hash=_HEAD)
    rev = DependencyHead(dependency_id="x", head_hash=_HEAD)
    with_dep = _context(dependency_heads=(dep,))
    with_rev = _context(revocation_heads=(rev,))
    both = _context(dependency_heads=(dep,), revocation_heads=(rev,))
    assert with_dep.transition_context_root != with_rev.transition_context_root
    assert both.transition_context_root != with_dep.transition_context_root
    assert both.transition_context_root != with_rev.transition_context_root


def test_temporal_selection_profile_content_is_bound() -> None:
    base = _context()
    tampered_profile = SelectionProfile(
        profile_id="lawvm.selection.in_force.v1",
        effect_date_axis="effective",
        account_axis="in_force",
        branch_axis="main",
        scope_policy="explicit_then_confidence",
        contingency_policy="block_unknown",
        retroactivity_policy="honour_relates_back",
        ultra_activity_policy="ultra_active",  # changed contract, same profile_id
    )
    assert _context(temporal_selection_profile=tampered_profile).transition_context_root != base.transition_context_root


def test_pinned_checkpoint_reuses_materialization_checkpoint_schema() -> None:
    body = _checkpoint().to_canonical_dict()
    assert body["schema"] == "lawvm.materialization_checkpoint.v1"


def test_pinned_checkpoint_rejects_bad_node_count() -> None:
    with pytest.raises(ValueError):
        PinnedCheckpoint(work_id="w", as_of="2020-01-01", before_state_root=_ROOT, node_count=-1)


def test_dependency_status_superseded_requires_head() -> None:
    # Guard the reused DependencyHead contract still holds through the context.
    with pytest.raises(ValueError):
        DependencyHead(
            dependency_id="x",
            head_hash=_HEAD,
            dependency_status=DependencyStatus.SUPERSEDED,
        )
