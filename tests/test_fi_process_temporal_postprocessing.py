from __future__ import annotations

import datetime as dt

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.process_temporal_postprocessing import (
    KumotaanScopeConfidence,
    KumotaanTargetStatus,
    _build_kumotaan_target_candidate_account,
    _chapter_section_map_for_addresses,
)
from lawvm.finland.statute import ReplayState


def _chapter_section(chapter: str, section: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.CHAPTER,
        label=chapter,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=section,
            ),
        ),
    )


def test_kumotaan_target_account_uses_declared_amendment_date() -> None:
    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _chapter_section("1", "5a"),
                _chapter_section("2", "9"),
            ),
        )
    )

    account = _build_kumotaan_target_candidate_account(
        labels=["5a", "9"],
        chapter_section_map={"1": {"5a"}, "2": {"9"}},
        state=state,
        amendment_id="2025/212",
        default_effective_date=dt.date(2025, 7, 1),
        primary_ownership=(),
    )

    assert tuple(
        candidate.target_status for candidate in account.candidates
    ) == (
        KumotaanTargetStatus.UNIQUE,
        KumotaanTargetStatus.UNIQUE,
    )
    assert all(
        candidate.scope_confidence
        is KumotaanScopeConfidence.EXPLICIT_SOURCE
        for candidate in account.candidates
    )
    assert {
        candidate.effective_date for candidate in account.candidates
    } == {dt.date(2025, 7, 1)}


def test_kumotaan_address_projection_preserves_exact_chapter_scope() -> None:
    addresses = (
        LegalAddress(
            path=(("chapter", "1"), ("section", "5a"))
        ),
        LegalAddress(
            path=(("chapter", "2"), ("section", "5a"))
        ),
    )

    assert _chapter_section_map_for_addresses(addresses) == {
        "1": {"5a"},
        "2": {"5a"},
    }
