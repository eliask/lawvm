"""Focused UK source_state TargetResolutionCoverage typed-until-nest pins."""

from lawvm.core.target_resolution import (
    TARGET_AMBIGUOUS,
    TARGET_RECOVERED,
    TargetResolutionCoverage,
)
from lawvm.uk_legislation.source_state import (
    _uk_affecting_source_ambiguous_target_resolution,
    _uk_affecting_source_recovered_target_resolution,
    uk_affecting_act_duplicate_structural_label_sibling_selected,
    uk_affecting_act_implicit_first_subparagraph_context_ignored,
    uk_affecting_act_nonaddressable_schedule_part_context_ignored,
    uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected,
    uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected,
    uk_affecting_act_parenthesized_source_suffix_selected,
    uk_affecting_act_shared_block_amendment_payload_for_placement_selected,
    uk_affecting_act_single_unnumbered_schedule_context_ignored,
)

_LOCATOR = "https://www.legislation.gov.uk/ukpga/2020/1/data.xml"
_AUTHORITY = "AFFECTING_ACT_TEXT"


def _assert_coverage_stays_typed_until_nest(
    *,
    typed: TargetResolutionCoverage,
    observation: dict[str, object],
    nest_detail: dict[str, object],
    expected_status: str,
) -> None:
    assert type(typed) is TargetResolutionCoverage
    expected_wire = typed.to_diagnostic_detail()
    nest = {**nest_detail, "target_resolution": typed.to_diagnostic_detail()}
    assert observation["target_resolution"] == expected_wire
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == expected_status


def test_uk_nonaddressable_schedule_part_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 2 Part 1 para. 3"
    normalized = "Sch. 2 para. 3"
    rule_id = "uk_affecting_act_nonaddressable_schedule_part_context_ignored"
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "UK effects metadata named a schedule Part context represented as "
            "an ancestor in the affecting-source XML."
        ),
        source_target=affecting_provisions,
        selected_target=normalized,
        detail={
            "requested_part_label": "Part 1",
            "extracted_element_id": "schedule-2-paragraph-3",
            "authority_layer": _AUTHORITY,
            "jurisdiction_status": "nonaddressable_schedule_part_context_ignored",
        },
    )
    observation = uk_affecting_act_nonaddressable_schedule_part_context_ignored(
        effect_id="eff-nsp",
        affecting_act_id="ukpga/2020/1",
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        requested_part_label="Part 1",
        normalized_affecting_provisions=normalized,
        extracted_element_id="schedule-2-paragraph-3",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "requested_part_label": "Part 1",
            "normalized_affecting_provisions": normalized,
            "extracted_element_id": "schedule-2-paragraph-3",
        },
        expected_status=TARGET_RECOVERED,
    )
    assert observation["target_resolution"]["scope_confidence"] == "explicit_source_with_context"


def test_uk_implicit_first_subparagraph_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 4 para. 2(1)(a)"
    normalized = "Sch. 4 para. 2(a)"
    rule_id = "uk_affecting_act_implicit_first_subparagraph_context_ignored"
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "UK effects metadata included an implicit first-subparagraph source "
            "context while the affecting-source XML exposes the child directly."
        ),
        source_target=affecting_provisions,
        selected_target=normalized,
        detail={
            "extracted_element_id": "schedule-4-paragraph-2-a",
            "authority_layer": _AUTHORITY,
            "jurisdiction_status": "implicit_first_subparagraph_context_ignored",
        },
    )
    observation = uk_affecting_act_implicit_first_subparagraph_context_ignored(
        effect_id="eff-ifsp",
        affecting_act_id="ukpga/2020/1",
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        normalized_affecting_provisions=normalized,
        extracted_element_id="schedule-4-paragraph-2-a",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "normalized_affecting_provisions": normalized,
            "extracted_element_id": "schedule-4-paragraph-2-a",
        },
        expected_status=TARGET_RECOVERED,
    )


def test_uk_parenthesized_source_suffix_selected_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 37 para. 11(1)(2)(a)"
    normalized = "Sch. 37 para. 11(2)(a)"
    rule_id = "uk_affecting_act_parenthesized_source_suffix_selected"
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "The source citation was normalized only to a unique typed "
            "sequence-map suffix present in the official affecting XML."
        ),
        source_target=affecting_provisions,
        selected_target=normalized,
        detail={
            "dropped_parenthesized_prefix": "(1)",
            "dropped_parenthesized_suffix": "",
            "extracted_element_id": "schedule-37-paragraph-11-2-a",
            "extracted_element_tag": "P2",
            "authority_layer": _AUTHORITY,
        },
    )
    observation = uk_affecting_act_parenthesized_source_suffix_selected(
        effect_id="eff-pss",
        affecting_act_id="ukpga/2020/1",
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        normalized_affecting_provisions=normalized,
        extracted_element_id="schedule-37-paragraph-11-2-a",
        extracted_element_tag="P2",
        dropped_parenthesized_prefix="(1)",
        dropped_parenthesized_suffix="",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "normalized_affecting_provisions": normalized,
            "dropped_parenthesized_prefix": "(1)",
            "extracted_element_id": "schedule-37-paragraph-11-2-a",
        },
        expected_status=TARGET_RECOVERED,
    )


def test_uk_parenthesized_source_suffix_ambiguous_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 37 para. 11(1)(a)(2)(a)"
    candidate_ids = ["schedule-37-paragraph-11-1-a-2-a", "schedule-37-paragraph-11-2-a-1-a"]
    rule_id = "uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected"
    typed = _uk_affecting_source_ambiguous_target_resolution(
        rule_id=rule_id,
        reason=(
            "More than one official source node matched the longest parsed "
            "parenthesized suffix."
        ),
        source_target=affecting_provisions,
        candidate_count=len(candidate_ids),
        detail={
            "candidate_element_ids": tuple(candidate_ids),
            "candidate_length": 4,
            "authority_layer": _AUTHORITY,
        },
    )
    observation = uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected(
        effect_id="eff-psa",
        affecting_act_id="ukpga/2020/1",
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        candidate_element_ids=candidate_ids,
        candidate_length=4,
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={"candidate_element_ids": candidate_ids, "candidate_length": 4},
        expected_status=TARGET_AMBIGUOUS,
    )
    assert observation["blocking"] is True


def test_uk_parenthesized_source_suffix_operational_sibling_target_resolution_stays_typed_until_nest() -> (
    None
):
    affecting_provisions = "Sch. 37 para. 11(1)(a)(2)(d)"
    normalized = "Sch. 37 para. 11(1)(a)"
    candidate_ids = ["schedule-37-paragraph-11-1-a", "schedule-37-paragraph-11-2-d"]
    non_substantive = ["schedule-37-paragraph-11-2-d"]
    rule_id = (
        "uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected"
    )
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "A typed effect-family fragment selected one operative source "
            "sibling; all other longest-suffix candidates were dot shells."
        ),
        source_target=affecting_provisions,
        selected_target=normalized,
        candidate_count=len(candidate_ids),
        detail={
            "candidate_element_ids": tuple(candidate_ids),
            "non_substantive_candidate_ids": tuple(non_substantive),
            "effect_action": "words substituted",
            "authority_layer": _AUTHORITY,
        },
    )
    observation = uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected(
        effect_id="eff-pssos",
        affecting_act_id="ukpga/2020/1",
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        normalized_affecting_provisions=normalized,
        extracted_element_id="schedule-37-paragraph-11-1-a",
        extracted_element_tag="P3",
        candidate_element_ids=candidate_ids,
        non_substantive_candidate_ids=non_substantive,
        effect_action="words substituted",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "normalized_affecting_provisions": normalized,
            "candidate_element_ids": candidate_ids,
            "effect_action": "words substituted",
        },
        expected_status=TARGET_RECOVERED,
    )


def test_uk_duplicate_structural_label_sibling_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 1 para. 12(a)"
    affected_provisions = "s. 58(2)"
    candidate_ids = ["schedule-1-paragraph-12-an1", "schedule-1-paragraph-12-an2"]
    rule_id = "uk_affecting_act_duplicate_structural_label_sibling_selected"
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "The exact same-parent candidate set had one sibling whose "
            "typed payload labels matched the affected target suffix."
        ),
        source_target=affecting_provisions,
        selected_target=affecting_provisions,
        candidate_count=len(candidate_ids),
        detail={
            "parent_element_id": "schedule-1-paragraph-12",
            "requested_label": "a",
            "candidate_element_ids": tuple(candidate_ids),
            "selected_element_id": "schedule-1-paragraph-12-an1",
            "payload_labels": ("a",),
            "target_suffix_labels": ("2",),
            "effect_action": "substituted",
            "replay_authorized": False,
        },
    )
    observation = uk_affecting_act_duplicate_structural_label_sibling_selected(
        effect_id="eff-dsls",
        affecting_act_id="ukpga/2020/1",
        affected_provisions=affected_provisions,
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        parent_element_id="schedule-1-paragraph-12",
        requested_label="a",
        candidate_element_ids=candidate_ids,
        selected_element_id="schedule-1-paragraph-12-an1",
        selected_element_tag="P3",
        payload_labels=["a"],
        target_suffix_labels=["2"],
        effect_action="substituted",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "affecting_provisions": affecting_provisions,
            "selected_element_id": "schedule-1-paragraph-12-an1",
            "candidate_element_ids": candidate_ids,
        },
        expected_status=TARGET_RECOVERED,
    )
    assert observation["target_resolution"]["replay_authorized"] is False


def test_uk_shared_block_amendment_payload_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 37 para. 11(1)(2)(a)"
    affected_provisions = "s. 17(1A)"
    candidate_source_ids = ["schedule-37-paragraph-11-1", "schedule-37-paragraph-11-2"]
    rule_id = "uk_affecting_act_shared_block_amendment_payload_for_placement_selected"
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "A typed placement instruction and a unique same-container payload "
            "sibling jointly identify the source payload."
        ),
        source_target=affecting_provisions,
        selected_target=affected_provisions,
        candidate_count=len(candidate_source_ids),
        detail={
            "placement_instruction_id": "schedule-37-paragraph-11-2",
            "payload_source_id": "schedule-37-paragraph-11-1",
            "payload_container_id": "schedule-37-paragraph-11-1-block-1",
            "candidate_source_ids": tuple(candidate_source_ids),
            "target_section_label": "17",
            "target_anchor_subsection_label": "1",
            "target_inserted_subsection_label": "1A",
            "replay_authorized": False,
        },
    )
    observation = uk_affecting_act_shared_block_amendment_payload_for_placement_selected(
        effect_id="eff-sbap",
        affecting_act_id="ukpga/2020/1",
        affected_provisions=affected_provisions,
        affecting_provisions=affecting_provisions,
        locator=_LOCATOR,
        authority_layer=_AUTHORITY,
        placement_instruction_id="schedule-37-paragraph-11-2",
        placement_instruction_tag="P2",
        placement_instruction_text_preview="In section 17(1), after subsection (1) insert—",
        payload_source_id="schedule-37-paragraph-11-1",
        payload_source_tag="P2",
        payload_container_tag="BlockAmendment",
        payload_container_id="schedule-37-paragraph-11-1-block-1",
        candidate_source_ids=candidate_source_ids,
        target_section_label="17",
        target_anchor_subsection_label="1",
        target_inserted_subsection_label="1A",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "affecting_provisions": affecting_provisions,
            "affected_provisions": affected_provisions,
            "payload_source_id": "schedule-37-paragraph-11-1",
        },
        expected_status=TARGET_RECOVERED,
    )
    assert observation["target_resolution"]["selected_target"] == affected_provisions


def test_uk_single_unnumbered_schedule_target_resolution_stays_typed_until_nest() -> None:
    affecting_provisions = "Sch. 1 para. 8"
    normalized = "Sch. para. 8"
    rule_id = "uk_affecting_act_single_unnumbered_schedule_context_ignored"
    typed = _uk_affecting_source_recovered_target_resolution(
        rule_id=rule_id,
        reason=(
            "UK effects metadata named Schedule 1 while the affecting-source XML "
            "exposes a single unnumbered Schedule context."
        ),
        source_target=affecting_provisions,
        selected_target=normalized,
        detail={
            "requested_schedule_label": "1",
            "schedule_element_id": "schedule",
            "source_instruction_id": "schedule-paragraph-8",
            "extracted_element_id": "",
            "authority_layer": _AUTHORITY,
            "jurisdiction_status": "single_unnumbered_schedule_context_ignored",
        },
    )
    observation = uk_affecting_act_single_unnumbered_schedule_context_ignored(
        effect_id="eff-sus",
        affecting_act_id="ssi/2006/536",
        affecting_provisions=affecting_provisions,
        locator="https://www.legislation.gov.uk/ssi/2006/536/data.xml",
        authority_layer=_AUTHORITY,
        requested_schedule_label="1",
        normalized_affecting_provisions=normalized,
        schedule_element_id="schedule",
        source_instruction_id="schedule-paragraph-8",
        extracted_element_id="",
    )
    _assert_coverage_stays_typed_until_nest(
        typed=typed,
        observation=observation,
        nest_detail={
            "requested_schedule_label": "1",
            "normalized_affecting_provisions": normalized,
            "schedule_element_id": "schedule",
        },
        expected_status=TARGET_RECOVERED,
    )
