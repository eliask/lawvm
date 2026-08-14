from __future__ import annotations

import pytest

from lawvm.poland.amendment_ast import PLSourceClause
from lawvm.poland.amendment_parser import parse_poland_amendment_program
from lawvm.poland.drafting_rules import (
    PLDraftingPolicyId,
    PLDraftingPolicySelectionError,
    select_poland_drafting_policy,
)


def test_drafting_policy_boundary_is_versioned_without_retrospective_use() -> None:
    assert select_poland_drafting_policy("2026-02-28").policy_id is PLDraftingPolicyId.PRE_2026
    assert select_poland_drafting_policy("2026-03-01").policy_id is PLDraftingPolicyId.FROM_2026_03_01
    assert select_poland_drafting_policy("2026-08-12").source_publication_id == "DU/2026/300"


def test_drafting_policy_requires_an_explicit_iso_date() -> None:
    with pytest.raises(PLDraftingPolicySelectionError, match="SOURCE_DATE_REQUIRED"):
        select_poland_drafting_policy("")
    with pytest.raises(PLDraftingPolicySelectionError, match="SOURCE_DATE_INVALID"):
        select_poland_drafting_policy("1 marca 2026")
    with pytest.raises(PLDraftingPolicySelectionError, match="SOURCE_DATE_INVALID"):
        select_poland_drafting_policy("2026-03-01T00:00:00")


def test_parser_carries_selected_policy_without_authorizing_replay() -> None:
    policy = select_poland_drafting_policy("2026-03-01")
    program = parse_poland_amendment_program(
        [
            PLSourceClause(
                source_work_id="DU/2026/100",
                target_work_id="DU/2000/718",
                text="art. 5 otrzymuje brzmienie: „Nowe brzmienie”.",
            )
        ],
        source_work_id="DU/2026/100",
        target_work_id="DU/2000/718",
        drafting_policy=policy,
    )

    assert program.drafting_policy_id is PLDraftingPolicyId.FROM_2026_03_01
    assert program.to_jsonable()["replay_authorized"] is False
