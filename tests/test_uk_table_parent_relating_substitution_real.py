"""Real-source regressions for parent-scoped table-entry substitutions."""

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

def test_real_uksi_2009_2035_parent_table_entry_substitutions_lower() -> None:
    expected = {
        "key-04447d4264643bd046022d13842345e8": (
            "section 217 of ICTA",
            "section 217(4);",
        ),
        "key-95d7b07143814a840e551b873bc2a2b5": (
            "section 250(6) and (7) of ICTA",
            "section 250(6)",
        ),
        "key-3f32cabfe61d0a240286313d81da4103": (
            "paragraphs 2 to 4 of Schedule 12 to FA 1989",
            "paragraphs 3 and 4 of Schedule 12 to the Finance Act 1989",
        ),
    }
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        by_id = {effect.effect_id: effect for effect in effects}
        assert expected.keys() <= by_id.keys()
        for effect_id, (relating_text, replacement) in expected.items():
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
            assert op.text_patch is not None
            assert op.text_patch.selector.match_text == "TABLE_CELL_WHOLE_TEXT"
            assert op.text_patch.replacement == replacement
            assert (
                "text_rewrite_rule:"
                "uk_effect_source_parent_table_entry_relating_substitution_text_patch"
                in op.provenance_tags
            )
            selector_tags = [
                tag
                for tag in op.provenance_tags
                if tag.startswith("table_cell_selector:")
            ]
            assert selector_tags, effect_id
            assert f'"relating_text": "{relating_text}"' in selector_tags[0]
            assert '"preimage_mode": "whole_cell_nonempty"' in selector_tags[0]
            assert any(
                row.get("rule_id")
                == "uk_effect_source_parent_table_entry_relating_substitution_text_patch"
                and row.get("blocking") is False
                for row in lowering_records
            )

def test_real_uksi_2009_2035_carried_entry_fragment_remains_blocked() -> None:
    effect_id = "key-dd8c91751964241349777b9f3bf08686"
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
    assert ops == []
    assert any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        and row.get("blocking") is True
        for row in lowering_records
    )
