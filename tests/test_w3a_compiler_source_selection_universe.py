"""Real-owner tests for Finland W3A pinned universe observation."""

from dataclasses import replace

import pytest

from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    PinnedUniverseMember,
    PinnedUniverseViolation,
    build_pinned_candidate_universe,
    check_pinned_candidate_universe,
)

# Synthetic lab tip — does not bind the reviewed historical digest declaration.
_LAB_REQ = replace(
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    claim=replace(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim,
        tip_pin="synthetic_w3a_lab_v0",
    ),
)


def _member(
    amendment_id: str,
    digest: str,
    *,
    revision_id: str | None = None,
    present: bool = True,
    language: str = "fi",
) -> PinnedUniverseMember:
    return PinnedUniverseMember(
        amendment_id=amendment_id,
        edge_kind="amends",
        archive_present=present,
        revision_id=revision_id or f"rev:{amendment_id}:{digest[:12]}",
        content_digest=digest,
        expression_language=language,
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
    assert "section" not in req.source_unit_scope


def test_pinned_universe_root_stable_and_rejects_latest_basis() -> None:
    tip = _LAB_REQ.claim.tip_pin
    members = (
        _member("2026/87", "a" * 64),
        _member("2025/1", "b" * 64),
    )
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=members,
        tip_pin=tip,
    )
    assert check_pinned_candidate_universe(universe) == ()
    rebuilt = build_pinned_candidate_universe(
        _LAB_REQ,
        members=members,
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
    tip = _LAB_REQ.claim.tip_pin
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=(_member("2026/87", "c" * 64, present=False),),
        tip_pin=tip,
    )
    assert (
        PinnedUniverseViolation.REQUIRED_AMENDING_ARCHIVE_MISSING
        in check_pinned_candidate_universe(universe)
    )


def test_observe_real_child_edges_for_2023_127_when_index_available() -> None:
    from lawvm.finland.amendment_selection import amendment_child_edges_by_parent
    from lawvm.finland.corpus import get_corpus_store
    from lawvm.finland.source_model import content_digest_witness
    from lawvm.core.source_read_result import SourceReadProduced

    edges_by_parent = amendment_child_edges_by_parent()
    raw = edges_by_parent.get("2023/127")
    if not raw:
        pytest.skip("no child edges for 2023/127 in local index")

    store = get_corpus_store()
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    members: list[PinnedUniverseMember] = []
    for aid, kind in raw:
        staged = store.read_source_staged(aid)
        if not isinstance(staged.value, SourceReadProduced):
            members.append(
                PinnedUniverseMember(
                    amendment_id=aid,
                    edge_kind=kind,
                    archive_present=False,
                    revision_id=f"rev:{aid}:absent",
                    content_digest="0" * 64,
                    expression_language="fi",
                )
            )
            continue
        digest = content_digest_witness(staged.value.data).digest
        members.append(
            PinnedUniverseMember(
                amendment_id=aid,
                edge_kind=kind,
                archive_present=True,
                revision_id=f"rev:{aid}:{digest[:16]}",
                content_digest=digest,
                expression_language="fi",
            )
        )
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=tuple(members),
        tip_pin=tip,
    )
    member_ids = {m.amendment_id for m in universe.members}
    assert "2026/87" in member_ids
