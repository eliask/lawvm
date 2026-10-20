"""Source-proved grouped repeal-table word lists."""

import json

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.provenance_notes import NOTE_TABLE_CELL_SELECTOR
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.table_sources import (
    _uk_repeal_table_column_entry_groups,
)

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def test_grouped_column_entry_recognizer_preserves_reference_boundaries() -> None:
    groups = _uk_repeal_table_column_entry_groups(
        "In the first column of the Table in section 98— "
        "the entries relating to— section 234(7)(b), (8) and (9) of ICTA, "
        "section 250(6) of ICTA, and paragraph 3 of Schedule 12 to FA 1989."
    )

    assert len(groups) == 1
    assert groups[0].column_index == 1
    assert groups[0].grammar == "entries_relating_to"
    assert groups[0].entries == (
        "section 234(7)(b), (8) and (9) of ICTA",
        "section 250(6) of ICTA",
        "paragraph 3 of Schedule 12 to FA 1989",
    )
    assert (
        _uk_repeal_table_column_entry_groups(
            "In that column, the entries relating to— section 1 of ICTA, "
            "section 2 of ICTA."
        )
        == ()
    )

@pytest.mark.skipif(
    not _DB_PATH.exists(), reason="UK farchive is not available"
)
def test_real_grouped_column_entry_lists_lower_with_source_column_witness() -> None:
    expected = {
        "key-0c3217380818546507b74a0f23348126": (
            "section 217(4) of ICTA",
            "section 226(4) of ICTA",
            "section 234(7)(b), (8) and (9) of ICTA",
            "section 250(6) of ICTA",
            "section 768(9) of ICTA",
            "section 778 of ICTA",
            "paragraphs 3 and 4 of Schedule 12 to FA 1989",
        ),
        "key-3f96ca6f5038465254347cdbce6cf1be": (
            "section 216 of ICTA",
            "section 226(1) and (2) of ICTA",
            "section 234(5), (6) and (7)(a) of ICTA",
            "section 250(1) to (5) of ICTA",
            "paragraph 42 of Schedule 16 to FA 2002",
        ),
        "key-783fae72f4f9dfbee2a04712e81b6363": (
            "paragraph 2 of Schedule 15 to FA 1973",
            "section 42 of ICTA",
            "regulations under section 199 of FA 2003",
        ),
    }

    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive(
                "ukpga/1970/9", archive
            )
        }
        assert expected.keys() <= effects.keys()
        for effect_id, expected_entries in expected.items():
            effect = effects[effect_id]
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

            assert len(ops) == len(expected_entries), effect_id
            assert all(
                op.witness_rule_id
                == "uk_effect_repeal_table_grouped_column_entry_text_repeal"
                for op in ops
            )
            assert tuple(
                op.text_patch.selector.match_text
                for op in ops
                if op.text_patch is not None
            ) == expected_entries
            assert not any(
                record.get("blocking") is True for record in lowering_records
            )

            selector_tags = [
                tag
                for op in ops
                for tag in op.provenance_tags
                if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
            ]
            assert len(selector_tags) == len(expected_entries)
            selectors = [
                json.loads(tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
                for tag in selector_tags
            ]
            assert {selector["source_table_mode"] for selector in selectors} == {
                "grouped_column_entries"
            }
            assert all(
                tuple(selector["source_group_entry_texts"]) == expected_entries
                for selector in selectors
            )
