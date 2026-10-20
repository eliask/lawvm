"""UK source-lane selection evidence stays typed until nest in source_context."""

from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.uk_legislation.source_context import _nest_source_lane_selection_observation
from lawvm.uk_legislation.source_state import (
    uk_affecting_act_article_schedule_payload_source_extracted,
    uk_affecting_act_compound_payload_only_block_amendment_selected,
    uk_affecting_act_enacted_schedule_table_row_source_extracted,
    uk_affecting_act_single_amendment_child_source_selected,
)


def _assert_source_lane_stays_typed_until_nest(typed: SourceLaneSelectionEvidence) -> dict[str, object]:
    assert type(typed) is SourceLaneSelectionEvidence
    expected_wire = typed.to_diagnostic_detail()
    nest = _nest_source_lane_selection_observation(typed)
    assert nest == expected_wire
    assert nest["family"] == "source_lane_selection"
    return nest


def test_uk_article_schedule_payload_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_article_schedule_payload_source_extracted(
        effect_id="eff-1",
        affecting_act_id="uksi/2003/3076",
        affecting_provisions="art. 2 Sch.",
        locator="https://www.legislation.gov.uk/uksi/2003/3076/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        article_ref="art. 2",
        article_element_id="article-2",
        schedule_element_id="schedule",
        article_text_preview="For Part 1 of Schedule 3A, substitute the text set out in the Schedule.",
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_article_schedule_payload_source_extracted"
    assert nest["selected_source_lane"] == "attached_schedule_payload"


def test_uk_enacted_schedule_table_row_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_enacted_schedule_table_row_source_extracted(
        effect_id="eff-1",
        affecting_act_id="asp/2004/3",
        affected_provisions="sch. 1 para. 32B",
        affecting_provisions="Sch. 1",
        locator="https://www.legislation.gov.uk/asp/2004/3/enacted/data.xml",
        authority_layer="AFFECTING_ACT_ENACTED_TEXT",
        schedule_label="1",
        part_label="4",
        target_label="32b",
        source_row_text="32B NHS Health Scotland",
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_enacted_schedule_table_row_source_extracted"
    assert nest["selected_source_lane"] == "enacted_schedule_table_row_payload"


def test_uk_compound_payload_only_block_amendment_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_compound_payload_only_block_amendment_selected(
        effect_id="eff-1",
        affecting_act_id="ukpga/2023/1",
        affecting_provisions="Sch. 2 Pt. 1 para. 1(2)(a)",
        locator="https://www.legislation.gov.uk/ukpga/2023/1/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        source_row_tag="P3",
        source_row_id="schedule-2-paragraph-1-2-a",
        source_row_label="a",
        payload_container_tag="BlockAmendment",
        payload_text_preview="the 1996 Act means...",
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_compound_payload_only_block_amendment_selected"
    assert nest["selected_source_lane"] == "block_amendment_payload_container"


def test_uk_single_amendment_child_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_single_amendment_child_source_selected(
        effect_id="eff-1",
        affecting_act_id="uksi/2003/3076",
        affecting_provisions="art. 2",
        locator="https://www.legislation.gov.uk/uksi/2003/3076/enacted/data.xml",
        authority_layer="AFFECTING_ACT_ENACTED_TEXT",
        source_container_id="article-2",
        selected_child_id="article-2-2",
        selected_child_label="2",
        selected_child_text_preview="except in Scotland",
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_single_amendment_child_source_selected"
    assert nest["selected_source_lane"] == "single_amendment_child_payload"
