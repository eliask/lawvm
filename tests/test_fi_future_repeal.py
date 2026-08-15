from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.target_selector import (
    AddressSegment,
    ScopeStatus,
    TargetScope,
    TargetSelector,
)
from lawvm.finland.future_repeal import RepealTargetRef, build_future_repeal_suffix
from lawvm.finland.future_repeal_prescan import (
    PreScanRepealDiagnostic,
    PreScanRepealTargetsRequest,
    PreScanRepealTargetsSinks,
    _repeal_target_ref_from_selector,
)
from lawvm.finland.vts import VtsSkippedTarget, VtsSourceDiagnostic


def test_future_repeal_prescan_carriers_are_keyword_only_and_slotted() -> None:
    instances = (
        PreScanRepealDiagnostic(
            rule_id="rule",
            reason_code="missing_source",
            source_reason="reason",
            source_statute="1991/1",
        ),
        PreScanRepealTargetsRequest(muutoslait=[], corpus_store=cast(Any, object())),
        PreScanRepealTargetsSinks(),
    )
    for instance in instances:
        carrier = type(instance)
        assert hasattr(carrier, "__slots__")
        assert not hasattr(instance, "__dict__")
        assert not hasattr(carrier, "__match_args__")

    with pytest.raises(TypeError):
        cast(Any, PreScanRepealDiagnostic)("rule", "missing_source", "reason", "1991/1")
    with pytest.raises(TypeError):
        cast(Any, PreScanRepealTargetsRequest)([], cast(Any, object()))
    with pytest.raises(TypeError):
        cast(Any, PreScanRepealTargetsSinks)([])


def test_future_repeal_target_ref_is_keyword_only_and_slotted() -> None:
    target = RepealTargetRef.section("4a", "7")

    assert not hasattr(target, "__dict__")
    assert not hasattr(type(target), "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, RepealTargetRef)("section", "4a", "7")


def test_future_repeal_vts_evidence_carriers_are_keyword_only_and_slotted() -> None:
    skipped = VtsSkippedTarget(
        rule_id="rule",
        reason_code="unsupported_subitem_target",
        source_reason="reason",
        source_statute="1991/1",
        source_excerpt="excerpt",
        target_section="4a",
    )
    diagnostic = VtsSourceDiagnostic(
        rule_id="rule",
        reason_code="no_candidate_containers",
        source_reason="reason",
        source_statute="1991/1",
        source_excerpt="excerpt",
    )

    for instance in (skipped, diagnostic):
        assert not hasattr(instance, "__dict__")
        assert not hasattr(type(instance), "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, VtsSkippedTarget)(
            "rule",
            "unsupported_subitem_target",
            "reason",
            "1991/1",
            "excerpt",
            "4a",
        )
    with pytest.raises(TypeError):
        cast(Any, VtsSourceDiagnostic)(
            "rule",
            "no_candidate_containers",
            "reason",
            "1991/1",
            "excerpt",
        )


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
