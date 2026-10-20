"""Focused UK source_context typed-until-nest pins."""

from lawvm.core.target_resolution import TARGET_RECOVERED, TargetResolutionCoverage
from lawvm.uk_legislation.source_context import (
    _uk_source_context_single_unnumbered_schedule_target_resolution_coverage,
)


def test_uk_source_context_single_unnumbered_schedule_stays_typed_until_nest() -> None:
    typed = _uk_source_context_single_unnumbered_schedule_target_resolution_coverage(
        affecting_provisions="Sch. 1 para. 8",
        normalized_affecting_provisions="Sch. para. 8",
        requested_schedule_label="1",
        schedule_element_id="schedule",
        source_instruction_id="schedule-paragraph-8",
        extracted_element_id="",
        authority_layer="AFFECTING_ACT_TEXT",
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = {"target_resolution": typed.to_diagnostic_detail()}
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert nest["target_resolution"]["source_target"] == "Sch. 1 para. 8"
    assert nest["target_resolution"]["selected_target"] == "Sch. para. 8"
