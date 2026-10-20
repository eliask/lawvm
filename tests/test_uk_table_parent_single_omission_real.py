"""Real-source regressions for parent-scoped singular table-entry omissions."""

import json

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

pytestmark = pytest.mark.skipif(
    not _DB_PATH.exists(), reason="UK farchive is not available"
)

def test_real_uksi_2006_and_ukpga_2012_parent_table_omissions_lower() -> None:
    expected = {
        "key-0147002f89c89b478fc164d070e811fb": (
            2,
            "paragraph 6C of Schedule 3 to the Taxes Act 1988",
        ),
        "key-731649364d8d3bc7120d92ce7c712077": (
            1,
            "section 468P(6) of ICTA",
        ),
        "key-c45d51dcf0e2487ea3fc75b5c5f9bcae": (
            1,
            "regulations under section 468PB(3) of ICTA",
        ),
        "key-cff85ef3fd4736e3325cc4089432e83f": (
            1,
            "regulations under section 431E(1) of ICTA",
        ),
        "key-abb417746ab860584d6ccfb9f9bdb39f": (
            2,
            "section 76ZE(4) of ICTA",
        ),
        "key-a7f97825de8c6323eaab40528f628bbf": (
            1,
            "section 730(8) of ICTA",
        ),
    }
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        by_id = {effect.effect_id: effect for effect in effects}
        assert expected.keys() <= by_id.keys()
        for effect_id, (column_index, match_text) in expected.items():
            effect = by_id[effect_id]
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=[],
            )
            lowering_records: list[dict[str, object]] = []
            try:
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=lowering_records,
                )
            finally:
                evict_source_root_caches(selection.source_context.root)
            assert len(ops) == 1, effect_id
            op = ops[0]
            expected_rule = (
                "uk_effect_source_parent_table_column_entry_omission_text_patch"
                if effect_id
                in {
                    "key-0147002f89c89b478fc164d070e811fb",
                    "key-a7f97825de8c6323eaab40528f628bbf",
                }
                else "uk_effect_source_parent_single_table_column_entry_omission_text_patch"
            )
            assert op.witness_rule_id == expected_rule
            assert op.text_patch is not None
            assert op.text_patch.selector.match_text == match_text
            selector_tags = [
                tag
                for tag in op.provenance_tags
                if tag.startswith("table_cell_selector:")
            ]
            assert selector_tags, effect_id
            assert f'"column_index": {column_index}' in selector_tags[0]
            assert any(
                row.get("rule_id") == op.witness_rule_id
                and row.get("blocking") is False
                for row in lowering_records
            )

def test_real_ukpga_2004_12_deictic_table_omission_lowers_with_nearest_act_witness() -> None:
    effect_id = "key-c3be517a991849f0b25735b67bb69987"
    expected_match = (
        "regulations under section 566(1), (2) or (2A) of the Taxes Act 1988"
    )
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(effect for effect in effects if effect.effect_id == effect_id)
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering_records: list[dict[str, object]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    assert len(ops) == 1
    op = ops[0]
    assert op.action.value == "text_patch"
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == expected_match
    assert op.witness_rule_id == "uk_effect_table_column_entry_omission_text_patch"
    selector_tag = next(
        tag for tag in op.provenance_tags if tag.startswith("table_cell_selector:")
    )
    assert '"column_index": 2' in selector_tag
    assert '"match_scope": "full_cell"' in selector_tag
    assert '"source_deictic_antecedent_id": "schedule-12-paragraph-7-2"' in selector_tag
    assert any(
        row.get("rule_id") == "uk_effect_table_column_entry_omission_text_patch"
        and row.get("blocking") is False
        and row.get("match_text") == expected_match
        for row in lowering_records
    )

def test_real_explicit_column_quoted_repeals_carry_nested_table_selectors() -> None:
    expected = {
        "key-c0563080eeb432ca247bed66f1c39343": (
            1,
            ("Section 51 of this Act",),
        ),
        "key-65d67b23d61f512d06e0da7cb6d3c606": (
            2,
            ("Schedule 13;", "Schedule 13A, paragraphs 11, 12 and 13;"),
        ),
        "key-8a22621b18fe117e43b6d7d040070096": (
            1,
            ("Sections 23(4) and 49(4) of the Capital Allowances Act 1990",),
        ),
    }
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        by_id = {effect.effect_id: effect for effect in effects}
        assert expected.keys() <= by_id.keys()
        for effect_id, (column_index, match_texts) in expected.items():
            effect = by_id[effect_id]
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=[],
            )
            try:
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=[],
                )
            finally:
                evict_source_root_caches(selection.source_context.root)
            assert len(ops) == len(match_texts), effect_id
            selectors = []
            for op in ops:
                selector_tags = [
                    tag
                    for tag in op.provenance_tags
                    if tag.startswith("table_cell_selector:")
                ]
                assert len(selector_tags) == 1, effect_id
                selector = json.loads(
                    selector_tags[0].removeprefix("table_cell_selector:")
                )
                selectors.append(selector)
            assert [selector["match_text"] for selector in selectors] == list(match_texts)
            assert all(selector["column_index"] == column_index for selector in selectors)
            assert all(selector["match_scope"] == "contains" for selector in selectors)
            assert all(selector["allow_unique_descendant_table"] is True for selector in selectors)
def test_real_ukpga_2012_14_deictic_table_omission_lowers_with_nearest_schedule_witness() -> None:
    effect_id = "key-121a2fcced31ede1232eda5e9e865eb9"
    expected_match = "paragraph 7 of Schedule 35 to FA 2002"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(effect for effect in effects if effect.effect_id == effect_id)
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering_records: list[dict[str, object]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    assert len(ops) == 1
    op = ops[0]
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == expected_match
    assert op.witness_rule_id == (
        "uk_effect_source_parent_table_column_entry_omission_text_patch"
    )
    selector_tag = next(
        tag for tag in op.provenance_tags if tag.startswith("table_cell_selector:")
    )
    assert '"column_index": 2' in selector_tag
    assert '"source_deictic_antecedent_id": "schedule-39-paragraph-5-2-a-i"' in selector_tag
    assert '"source_deictic_antecedent_kind": "schedule"' in selector_tag
    assert '"source_deictic_reference": "Schedule 35 to FA 2002"' in selector_tag
    assert any(
        row.get("rule_id") == "uk_effect_source_parent_table_column_entry_omission_text_patch"
        and row.get("blocking") is False
        and row.get("match_text") == expected_match
        for row in lowering_records
    )

def test_real_ukpga_2009_10_section_98_column_omission_admits_named_table_carrier() -> None:
    """The live 2009/10 source names s. 98, whose table is nested under s. 98(3)."""
    effect_id = "key-9d0dac4c7b57983be5e108db0990ed29"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(effect for effect in effects if effect.effect_id == effect_id)
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering_records: list[dict[str, object]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith("table_cell_selector:")
    )
    selector = json.loads(selector_tag.removeprefix("table_cell_selector:"))
    assert selector["source_names_containing_target"] is True
    assert selector["source_parent_id"] == "schedule-17-paragraph-2"
    assert selector["allow_unique_descendant_table"] is True
    assert selector["table_marker_parent_target"] == "section:98"
    assert (
        selector["table_carrier_recovery_rule"]
        == "uk_replay_table_carrier_anchor_filtered_descendant_table"
    )
