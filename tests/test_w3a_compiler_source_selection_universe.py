"""Real-owner tests for Finland W3A pinned universe observation.

Exercises ``lawvm.finland.compiler_source_selection`` — not a tests-local
duplicate engine. Does not select revisions or wire ProcessAcquisitionContext.
"""

import pytest

from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    PinnedUniverseViolation,
    build_pinned_candidate_universe,
    check_pinned_candidate_universe,
)


def test_primary_profile_requirement_is_candidate_neutral() -> None:
    req_set = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0
    assert req_set.claim.profile_id == "fi_amendment_instruction_w3a_primary_v0"
    assert req_set.claim.amending_work_id == "2026/87"
    assert req_set.claim.affected_work_id == "2023/127"
    assert req_set.claim.currentness_required is False
    assert len(req_set.requirements) == 1
    req = req_set.requirements[0]
    assert req.role == "amendment_instruction_source"
    # Requirement must not encode downstream section Replace targets.
    assert "section" not in req.source_unit_scope


def test_pinned_universe_root_stable_and_rejects_latest_basis() -> None:
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    edges = (
        ("2026/87", "amends"),
        ("2025/1", "amends"),
    )
    presence = {"2026/87": True, "2025/1": True}
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=edges,
        archive_presence=presence,
        tip_pin=tip,
    )
    assert check_pinned_candidate_universe(universe) == ()
    rebuilt = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=edges,
        archive_presence=presence,
        tip_pin=tip,
    )
    assert rebuilt.population_root == universe.population_root

    from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse

    bad = PinnedCandidateUniverse(
        requirement_set=universe.requirement_set,
        members=universe.members,
        population_root=universe.population_root,
        universe_basis="latest_cached_editorial",
    )
    assert (
        PinnedUniverseViolation.IMPLICIT_LATEST_BASIS
        in check_pinned_candidate_universe(bad)
    )


def test_required_amending_archive_missing_is_typed_residual() -> None:
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=(("2026/87", "amends"),),
        archive_presence={"2026/87": False},
        tip_pin=tip,
    )
    assert (
        PinnedUniverseViolation.REQUIRED_AMENDING_ARCHIVE_MISSING
        in check_pinned_candidate_universe(universe)
    )


def test_observe_real_child_edges_for_2023_127_when_index_available() -> None:
    """Observation-only: finite edges include primary amending id when indexed."""
    from lawvm.finland.amendment_selection import amendment_child_edges_by_parent

    edges_by_parent = amendment_child_edges_by_parent()
    raw = edges_by_parent.get("2023/127")
    if not raw:
        pytest.skip("no child edges for 2023/127 in local index")

    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    child_edges = tuple((aid, kind) for aid, kind in raw)
    # Archive presence probe: treat listed edges as present for observation
    # closure of the edge set; byte read/digest pinning is a later W3A step.
    presence = {aid: True for aid, _ in child_edges}
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=child_edges,
        archive_presence=presence,
        tip_pin=tip,
    )
    member_ids = {m.amendment_id for m in universe.members}
    assert "2026/87" in member_ids
    # With presence=True for all edges, checker is clean for this observation.
    assert check_pinned_candidate_universe(universe) == ()
