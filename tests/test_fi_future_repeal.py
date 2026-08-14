from __future__ import annotations

import pytest

from lawvm.core.target_selector import (
    AddressSegment,
    ScopeStatus,
    TargetScope,
    TargetSelector,
)
from lawvm.finland.future_repeal import RepealTargetRef, build_future_repeal_suffix
from lawvm.finland.future_repeal_prescan import _repeal_target_ref_from_selector


def test_build_future_repeal_suffix_indexes_later_repeals_only() -> None:
    repeal_1 = RepealTargetRef.section("1")
    repeal_2 = RepealTargetRef.section("2")
    repeal_3 = RepealTargetRef.chapter("3")

    suffix = build_future_repeal_suffix([
        {repeal_1},
        {repeal_2},
        set(),
        {repeal_3},
    ])

    assert suffix == [
        {repeal_2, repeal_3},
        {repeal_3},
        {repeal_3},
        set(),
    ]


def test_selector_projection_preserves_scoped_section_target() -> None:
    selector = TargetSelector(
        relative_path=(AddressSegment("section", "4 a"),),
        scope=TargetScope(
            scope_status=ScopeStatus.EXPLICIT_SCOPE,
            path=(AddressSegment("chapter", "7 luku"),),
        ),
    )

    assert _repeal_target_ref_from_selector(selector) == RepealTargetRef.section("4a", "7")


@pytest.mark.parametrize(
    ("kind", "label", "expected"),
    [
        ("chapter", "3", RepealTargetRef.chapter("3")),
        ("part", "III", RepealTargetRef.part("3")),
    ],
)
def test_selector_projection_preserves_container_target(
    kind: str, label: str, expected: RepealTargetRef
) -> None:
    selector = TargetSelector(
        relative_path=(AddressSegment(kind, label),),
        scope=TargetScope(scope_status=ScopeStatus.UNSPECIFIED),
    )

    assert _repeal_target_ref_from_selector(selector) == expected


def test_selector_projection_declines_empty_focus_label() -> None:
    selector = TargetSelector(
        relative_path=(AddressSegment("section", ""),),
        scope=TargetScope(scope_status=ScopeStatus.UNSPECIFIED),
    )

    assert _repeal_target_ref_from_selector(selector) is None
