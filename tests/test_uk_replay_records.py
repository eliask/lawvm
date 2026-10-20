"""Focused UK replay_records typed-until-nest pins."""

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.target_resolution import TargetResolutionCoverage
from lawvm.uk_legislation.replay_records import (
    _uk_replay_recovery_target_resolution_coverage,
    uk_replay_recovery_action_target_detail,
)


def _source() -> OperationSource:
    return OperationSource(statute_id="ukpga/2026/99", title="Amending Act")


def _op(*, target: LegalAddress) -> LegalOperation:
    return LegalOperation(
        op_id="uk-test-replay-records-recovery",
        action=StructuralAction.TEXT_PATCH,
        target=target,
        source=_source(),
        sequence=1,
    )


def test_uk_replay_recovery_target_resolution_stays_typed_until_nest() -> None:
    source_target = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    recovery_target = LegalAddress(path=(("section", "1"), ("subsection", "2A")))
    op = _op(target=source_target)
    recovery_identity = "section:1/subsection:2A"

    typed = _uk_replay_recovery_target_resolution_coverage(
        op,
        recovery_target,
        family="target_resolution_recovery",
        rule_id="uk_replay_recovery_test_rule",
        reason="recovery_selected_alternate_target",
        recovery_target=recovery_identity,
        source_shape="unique_child_leaf",
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    detail = uk_replay_recovery_action_target_detail(
        op,
        recovery_target,
        family="target_resolution_recovery",
        rule_id="uk_replay_recovery_test_rule",
        reason="recovery_selected_alternate_target",
        recovery_target=recovery_identity,
        source_shape="unique_child_leaf",
    )
    assert detail["target_resolution"] == expected_wire
    assert detail["target_resolution"]["target_resolution_status"] == "recovered"
    assert detail["target_resolution"]["selected_target"] == recovery_identity
    assert detail["target_resolution"]["scope_confidence"] == "fallback"
    assert detail["target_resolution"]["family"] == "target_resolution"
