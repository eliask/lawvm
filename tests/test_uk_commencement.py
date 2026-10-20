"""Focused UK commencement typed-until-nest pins."""

from lawvm.core.target_resolution import TargetResolutionCoverage
from lawvm.core.temporal_resolution import (
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TemporalResolutionEvidence,
)
from lawvm.uk_legislation.commencement import (
    _uk_commencement_diagnostic,
    _uk_commencement_undated_effects_temporal_resolution_evidence,
    _uk_commencement_unnumbered_schedule_target_resolution_coverage,
)


def test_uk_commencement_unnumbered_schedule_target_resolution_stays_typed_until_nest() -> None:
    source_ref = "Sch. para. 18"
    selected_schedule_target = "schedule:SCHEDULE 1"

    typed = _uk_commencement_unnumbered_schedule_target_resolution_coverage(
        source_ref=source_ref,
        selected_schedule_target=selected_schedule_target,
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    observation = _uk_commencement_diagnostic(
        rule_id="uk_commencement_unnumbered_single_schedule_target_resolved",
        family="target_resolution_recovery",
        reason=(
            "UK commencement metadata named an unnumbered schedule target; "
            "the enacted source has exactly one schedule root."
        ),
        source_ref=source_ref,
        target_resolution=typed.to_diagnostic_detail(),
    )
    assert observation["target_resolution"] == expected_wire
    assert observation["target_resolution"]["target_resolution_status"] == "fallback_resolved"
    assert observation["target_resolution"]["selected_target"] == selected_schedule_target
    assert observation["target_resolution"]["scope_confidence"] == "fallback"


def test_uk_commencement_undated_effects_temporal_resolution_stays_typed_until_nest() -> None:
    effect_count = 2
    effect_types = ("Appointed Day(s)", "Coming into force")

    typed = _uk_commencement_undated_effects_temporal_resolution_evidence()
    assert type(typed) is TemporalResolutionEvidence

    expected_wire = typed.to_diagnostic_detail()
    observation = _uk_commencement_diagnostic(
        rule_id="uk_commencement_undated_effects_block_self_commencement",
        family="temporal_recovery",
        reason=(
            "UK source has commencement-style effect rows, but none "
            "has a replay-applicable effective date; LawVM will not "
            "silently treat the whole instrument as commenced."
        ),
        effect_count=effect_count,
        effect_types=effect_types,
        temporal_resolution=typed.to_diagnostic_detail(),
    )
    assert observation["temporal_resolution"] == expected_wire
    assert (
        observation["temporal_resolution"]["temporal_resolution_status"]
        == TEMPORAL_UNKNOWN_EFFECTIVE_DATE
    )
    assert observation["temporal_resolution"]["reason"] == "missing_replay_applicable_effective_date"
