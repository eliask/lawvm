"""UK source-lane selection evidence stays typed until nest in source_context."""

from typing import TypedDict

from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.uk_legislation.source_context import _nest_source_lane_selection_observation
from lawvm.uk_legislation.source_state import (
    uk_affecting_act_article_schedule_payload_source_extracted,
    uk_affecting_act_block_amendment_target_source_selected,
    uk_affecting_act_compound_payload_only_block_amendment_selected,
    uk_affecting_act_current_editorial_gap_enacted_source_selected,
    uk_affecting_act_current_embedded_table_gap_enacted_source_selected,
    uk_affecting_act_current_nonoperative_enacted_source_selected,
    uk_affecting_act_current_placement_enacted_source_selected,
    uk_affecting_act_current_shell_enacted_source_selected,
    uk_affecting_act_enacted_schedule_table_row_source_extracted,
    uk_affecting_act_missing_current_enacted_source_selected,
    uk_affecting_act_single_amendment_child_source_selected,
)


class _CurrentEnactedFixture(TypedDict):
    effect_id: str
    affecting_act_id: str
    affecting_provisions: str
    current_locator: str
    enacted_locator: str
    current_source_size: int
    enacted_source_size: int
    current_text_preview: str
    enacted_text_preview: str


_CURRENT_ENACTED_FIXTURE: _CurrentEnactedFixture = {
    "effect_id": "eff-1",
    "affecting_act_id": "ukpga/2022/32",
    "affecting_provisions": "s. 175(2)(b)",
    "current_locator": "https://www.legislation.gov.uk/ukpga/2022/32/data.xml",
    "enacted_locator": "https://www.legislation.gov.uk/ukpga/2022/32/enacted/data.xml",
    "current_source_size": 123,
    "enacted_source_size": 456,
    "current_text_preview": ". . . .",
    "enacted_text_preview": "In section 17, after subsection (1), insert subsection (1A).",
}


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


def test_uk_current_shell_enacted_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_current_shell_enacted_source_selected(**_CURRENT_ENACTED_FIXTURE)
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_current_shell_enacted_source_selected"
    assert nest["selected_source_lane"] == "enacted_xml"


def test_uk_current_placement_enacted_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_current_placement_enacted_source_selected(**_CURRENT_ENACTED_FIXTURE)
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_current_placement_enacted_source_selected"
    assert nest["selected_source_lane"] == "enacted_xml"


def test_uk_current_nonoperative_enacted_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_current_nonoperative_enacted_source_selected(
        **_CURRENT_ENACTED_FIXTURE,
        trigger="consolidated_target_provision",
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_current_nonoperative_enacted_source_selected"
    assert nest["selected_source_lane"] == "enacted_xml"
    assert nest["trigger"] == "consolidated_target_provision"


def test_uk_current_embedded_table_gap_enacted_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_current_embedded_table_gap_enacted_source_selected(
        **_CURRENT_ENACTED_FIXTURE,
        current_table_count=0,
        enacted_table_count=1,
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == (
        "uk_affecting_act_current_embedded_table_gap_enacted_source_selected"
    )
    assert nest["selected_source_lane"] == "enacted_xml"
    assert nest["current_table_count"] == 0
    assert nest["enacted_table_count"] == 1


def test_uk_current_editorial_gap_enacted_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_current_editorial_gap_enacted_source_selected(**_CURRENT_ENACTED_FIXTURE)
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_current_editorial_gap_enacted_source_selected"
    assert nest["selected_source_lane"] == "enacted_xml"


def test_uk_missing_current_enacted_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_missing_current_enacted_source_selected(
        effect_id=_CURRENT_ENACTED_FIXTURE["effect_id"],
        affecting_act_id=_CURRENT_ENACTED_FIXTURE["affecting_act_id"],
        affecting_provisions=_CURRENT_ENACTED_FIXTURE["affecting_provisions"],
        current_locator=_CURRENT_ENACTED_FIXTURE["current_locator"],
        enacted_locator=_CURRENT_ENACTED_FIXTURE["enacted_locator"],
        current_source_size=0,
        enacted_source_size=_CURRENT_ENACTED_FIXTURE["enacted_source_size"],
        enacted_text_preview=_CURRENT_ENACTED_FIXTURE["enacted_text_preview"],
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_missing_current_enacted_source_selected"
    assert nest["selected_source_lane"] == "enacted_xml"


def test_uk_block_amendment_target_source_lane_stays_typed_until_nest() -> None:
    typed = uk_affecting_act_block_amendment_target_source_selected(
        effect_id="eff-1",
        affecting_act_id="ukpga/2020/14",
        affected_provisions="s. 343",
        affecting_provisions="s. 104(1)",
        locator="https://www.legislation.gov.uk/ukpga/2020/14/data.xml",
        authority_layer="AFFECTING_ACT_TEXT",
        source_instruction_ancestor_tag="P3",
        source_instruction_ancestor_id="section-175-2-a",
        source_instruction_ancestor_label="a",
        source_instruction_ancestor_text_preview="In section 343, for subsection (1) substitute—",
        payload_container_tag="BlockAmendment",
        payload_target_tag="P2",
        payload_target_id="section-343-1",
        payload_target_label="343",
        rejected_extracted_tag="P2para",
        rejected_extracted_label="section-343-1",
        rejected_extracted_text_preview="shared payload text",
    )
    nest = _assert_source_lane_stays_typed_until_nest(typed)
    assert nest["rule_id"] == "uk_affecting_act_block_amendment_target_source_selected"
    assert nest["selected_source_lane"] == "block_amendment_source_instruction"
