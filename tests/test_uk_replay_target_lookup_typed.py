"""Focused UK replay_target_lookup typed-until-nest pins."""

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.target_resolution import (
    TARGET_AMBIGUOUS,
    TARGET_RECOVERED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.replay_records import (
    uk_replay_action_target_detail,
    uk_replay_recovery_action_target_detail,
)
from lawvm.uk_legislation.replay_target_lookup import (
    UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_PARAGRAPH_RESOLVED_RULE_ID,
    UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_SCHEDULE_ENTRY_RESOLVED_RULE_ID,
    UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID,
    _UK_REPLAY_SCHEDULE_P1GROUP_PARAGRAPH_WRAPPER_RESOLVED_RULE_ID,
    _uk_replay_ambiguous_recursive_descent_target_resolution_coverage,
    _uk_replay_recursive_descent_resolved_target_resolution_coverage,
    _uk_replay_schedule_p1group_paragraph_wrapper_target_resolution_coverage,
    _uk_replay_schedule_partition_transparent_target_resolution_coverage,
)


def _source() -> OperationSource:
    return OperationSource(statute_id="ukpga/2026/99", title="Amending Act")


def _op(*, op_id: str, target: LegalAddress) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        source=_source(),
        sequence=1,
    )


def test_uk_replay_schedule_partition_transparent_target_resolution_stays_typed_until_nest() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "SCHEDULE 1"),
            ("part", "Part 2"),
            ("paragraph", "5"),
        )
    )
    op = _op(
        op_id="uk-test-replay-target-lookup-partition-transparent",
        target=target,
    )

    typed = _uk_replay_schedule_partition_transparent_target_resolution_coverage(
        partition_rule_id=UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_PARAGRAPH_RESOLVED_RULE_ID,
        target=target,
        op=op,
        is_schedule_entry=False,
        paragraph_label="5",
        wrapper_kind="part",
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    detail = uk_replay_action_target_detail(
        op,
        target,
        blocking=False,
        paragraph_label="5",
        wrapper_kind="part",
        family="target_resolution_recovery",
        quirks_disposition=QuirksDisposition.APPLY,
        target_resolution=typed.to_diagnostic_detail(),
    )
    assert detail["target_resolution"] == expected_wire
    assert detail["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert detail["target_resolution"]["selected_target"] == legal_address_identity_token(target)
    assert detail["target_resolution"]["scope_confidence"] == "explicit_source_with_context"

    entry_typed = _uk_replay_schedule_partition_transparent_target_resolution_coverage(
        partition_rule_id=UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_SCHEDULE_ENTRY_RESOLVED_RULE_ID,
        target=target,
        op=op,
        is_schedule_entry=True,
        paragraph_label="5",
        wrapper_kind="part",
    )
    assert type(entry_typed) is TargetResolutionCoverage
    entry_detail = uk_replay_action_target_detail(
        op,
        target,
        blocking=False,
        paragraph_label="5",
        definition_term="5",
        wrapper_kind="part",
        family="target_resolution_recovery",
        quirks_disposition=QuirksDisposition.APPLY,
        target_resolution=entry_typed.to_diagnostic_detail(),
    )
    assert entry_detail["target_resolution"] == entry_typed.to_diagnostic_detail()
    assert (
        entry_detail["target_resolution"]["rule_id"]
        == UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_SCHEDULE_ENTRY_RESOLVED_RULE_ID
    )


def test_uk_replay_schedule_p1group_paragraph_wrapper_target_resolution_stays_typed_until_nest() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "SCHEDULE 2"),
            ("paragraph", "12"),
        )
    )
    op = _op(
        op_id="uk-test-replay-target-lookup-p1group-wrapper",
        target=target,
    )

    typed = _uk_replay_schedule_p1group_paragraph_wrapper_target_resolution_coverage(
        target=target,
        op=op,
        paragraph_label="12",
    )
    assert type(typed) is TargetResolutionCoverage
    assert typed.rule_id == _UK_REPLAY_SCHEDULE_P1GROUP_PARAGRAPH_WRAPPER_RESOLVED_RULE_ID

    expected_wire = typed.to_diagnostic_detail()
    detail = uk_replay_action_target_detail(
        op,
        target,
        blocking=False,
        paragraph_label="12",
        wrapper_kind="p1group",
        family="target_resolution_recovery",
        quirks_disposition=QuirksDisposition.APPLY,
        target_resolution=typed.to_diagnostic_detail(),
    )
    assert detail["target_resolution"] == expected_wire
    assert detail["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert detail["target_resolution"]["selected_target"] == legal_address_identity_token(target)


def test_uk_replay_ambiguous_recursive_descent_target_resolution_stays_typed_until_nest() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "SCHEDULE 1"),
            ("part", "Part 1"),
            ("paragraph", "3"),
        )
    )
    op = _op(
        op_id="uk-test-replay-target-lookup-ambiguous-recursive-descent",
        target=target,
    )
    candidates = (
        TargetResolutionCandidate(
            target="schedule:SCHEDULE 1/paragraph:3a",
            reason="recursive_descendant_kind_label_match",
            detail={"recovered_kind": "paragraph", "recovered_label": "3a"},
        ),
        TargetResolutionCandidate(
            target="schedule:SCHEDULE 1/paragraph:3b",
            reason="recursive_descendant_kind_label_match",
            detail={"recovered_kind": "paragraph", "recovered_label": "3b"},
        ),
    )

    typed = _uk_replay_ambiguous_recursive_descent_target_resolution_coverage(
        target=target,
        op=op,
        candidate_count=2,
        candidates=candidates,
    )
    assert type(typed) is TargetResolutionCoverage
    assert typed.rule_id == UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID

    expected_wire = typed.to_diagnostic_detail()
    detail = uk_replay_action_target_detail(
        op,
        target,
        blocking=True,
        family="target_resolution_recovery",
        original_target_path=legal_address_identity_token(target),
        recovered_path_step_kind="paragraph",
        recovered_path_step_label="3",
        candidate_count=2,
        candidate_paths=("paragraph:3a", "paragraph:3b"),
        target_resolution=typed.to_diagnostic_detail(),
    )
    assert detail["target_resolution"] == expected_wire
    assert detail["target_resolution"]["target_resolution_status"] == TARGET_AMBIGUOUS
    assert detail["target_resolution"]["blocking"] is True
    assert detail["target_resolution"]["candidate_count"] == 2


def test_uk_replay_recursive_descent_resolved_target_resolution_stays_typed_until_nest() -> None:
    target = LegalAddress(
        path=(
            ("schedule", "SCHEDULE 1"),
            ("part", "Part 1"),
            ("paragraph", "3"),
        )
    )
    op = _op(
        op_id="uk-test-replay-target-lookup-recursive-descent",
        target=target,
    )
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
