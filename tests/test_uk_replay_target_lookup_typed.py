"""Focused UK replay_target_lookup typed-until-nest pins."""

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.target_resolution import TARGET_RECOVERED, TargetResolutionCoverage
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.replay_records import uk_replay_recovery_action_target_detail
from lawvm.uk_legislation.replay_target_lookup import (
    _uk_replay_recursive_descent_resolved_target_resolution_coverage,
)


def _source() -> OperationSource:
    return OperationSource(statute_id="ukpga/2026/99", title="Amending Act")


def _op(*, target: LegalAddress) -> LegalOperation:
    return LegalOperation(
        op_id="uk-test-replay-target-lookup-recursive-descent",
        action=StructuralAction.TEXT_PATCH,
        target=target,
        source=_source(),
        sequence=1,
    )


def test_uk_replay_recursive_descent_resolved_target_resolution_stays_typed_until_nest() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "SCHEDULE 1"),
            ("part", "Part 1"),
            ("paragraph", "3"),
        )
    )
    op = _op(target=target)
    recovered_target = "schedule:SCHEDULE 1/paragraph:3"

    typed = _uk_replay_recursive_descent_resolved_target_resolution_coverage(
        target=target,
        op=op,
        recovered_target=recovered_target,
        recovered_kind="paragraph",
        recovered_label="3",
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    detail = uk_replay_recovery_action_target_detail(
        op,
        target,
        family="target_resolution_recovery",
        recovered_kind="paragraph",
        recovered_label="3",
        original_target_path=legal_address_identity_token(target),
        recovered_path_step_kind="paragraph",
        recovered_path_step_label="3",
        recovered_target=recovered_target,
        target_resolution=typed.to_diagnostic_detail(),
    )
    assert detail["target_resolution"] == expected_wire
    assert detail["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert detail["target_resolution"]["selected_target"] == recovered_target
    assert detail["target_resolution"]["scope_confidence"] == "fallback"
