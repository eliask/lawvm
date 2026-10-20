"""Focused UK effect_target_prelude typed-until-nest pins."""

from lawvm.core.ir import LegalAddress
from lawvm.core.target_resolution import TARGET_RECOVERED, TargetResolutionCoverage
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effect_target_prelude import (
    _uk_effect_enacted_schedule_table_row_part_target_resolution_coverage,
    _uk_effect_nonaddressable_schedule_part_insert_target_resolution_coverage,
    _uk_effect_source_text_schedule_paragraph_target_resolution_coverage,
)


def _schedule_paragraph_target(*, schedule: str, paragraph: str) -> LegalAddress:
    return LegalAddress(path=(("schedule", schedule), ("paragraph", paragraph)))


def _schedule_part_paragraph_target(
    *, schedule: str, part: str, paragraph: str
) -> LegalAddress:
    return LegalAddress(
        path=(
            ("schedule", schedule),
            ("part", part),
            ("paragraph", paragraph),
        )
    )


def test_uk_effect_enacted_schedule_table_row_part_target_resolution_stays_typed_until_nest() -> None:
    t_str = "Sch. 1 para. 3"
    target = _schedule_paragraph_target(schedule="SCHEDULE 1", paragraph="3")
    refined_target = _schedule_part_paragraph_target(
        schedule="SCHEDULE 1",
        part="Part 2",
        paragraph="3",
    )

    typed = _uk_effect_enacted_schedule_table_row_part_target_resolution_coverage(
        t_str=t_str,
        target=target,
        refined_target=refined_target,
        source_part_label="Part 2",
        extracted_el=None,
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = {
        "target_ref": t_str,
        "metadata_target": legal_address_identity_token(target),
        "refined_target": legal_address_identity_token(refined_target),
        "source_part_label": "Part 2",
        "source_rule_id": "",
        "source_row_text": "",
        "target_resolution": typed.to_diagnostic_detail(),
    }
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert nest["target_resolution"]["selected_target"] == legal_address_identity_token(
        refined_target
    )
    assert nest["target_resolution"]["scope_confidence"] == "explicit_source_with_context"


def test_uk_effect_source_text_schedule_paragraph_target_resolution_stays_typed_until_nest() -> None:
    t_str = "Sch. 2 para. 4"
    target = _schedule_paragraph_target(schedule="SCHEDULE 2", paragraph="5")
    refined_target = _schedule_paragraph_target(schedule="SCHEDULE 2", paragraph="4")

    typed = _uk_effect_source_text_schedule_paragraph_target_resolution_coverage(
        t_str=t_str,
        target=target,
        refined_target=refined_target,
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = {
        "target_ref": t_str,
        "metadata_target": legal_address_identity_token(target),
        "source_target": legal_address_identity_token(refined_target),
        "target_resolution": typed.to_diagnostic_detail(),
    }
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert nest["target_resolution"]["source_target"] == t_str
    assert nest["target_resolution"]["scope_confidence"] == "explicit_source"


def test_uk_effect_nonaddressable_schedule_part_insert_target_resolution_stays_typed_until_nest() -> None:
    t_str = "Sch. 3 Part 1 para. 2"
    target = _schedule_part_paragraph_target(
        schedule="SCHEDULE 3",
        part="Part 1",
        paragraph="2",
    )
    refined_target = _schedule_paragraph_target(schedule="SCHEDULE 3", paragraph="2")

    typed = _uk_effect_nonaddressable_schedule_part_insert_target_resolution_coverage(
        t_str=t_str,
        target=target,
        refined_target=refined_target,
        removed_part_label="Part 1",
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = {
        "target_ref": t_str,
        "metadata_target": legal_address_identity_token(target),
        "normalized_target": legal_address_identity_token(refined_target),
        "removed_part_label": "Part 1",
        "target_resolution": typed.to_diagnostic_detail(),
    }
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert nest["target_resolution"]["scope_confidence"] == "explicit_source_with_context"
