"""Real UK witnesses for source-owned paragraph target refinement."""

from pathlib import Path

import pytest

from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches


_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive"


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_103za_lettered_paragraph_omissions_refine_target_and_lower() -> None:
    from farchive import Farchive

    expected = {
        "key-0755c6b9248592f1273aec4c1ed36545": "d",
        "key-686e60788ee23ac7eb6981fe6c8245e7": "e",
        "key-a2c6a7c81149fd6102923f294242937e": "f",
        "key-16595f56e548a01e81345d0909def04d": "g",
        "key-f2b0fb9c03d72e23624bb9b40a78afbf": "ga",
        "key-5de8370fb9a316ce072ec15d656b258c": "i",
        "key-7bf3f030008244bf1b03fca831a4ea62": "k",
    }
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        by_id = {effect.effect_id: effect for effect in effects}
        selections = []
        try:
            for effect_id, label in expected.items():
                effect = by_id[effect_id]
                selection = select_source_for_effect(
                    effect=effect,
                    archive=archive,
                    applicability_mode="effective_date_plus_feed_applied",
                    extraction_cache={},
                    enacted_extraction_cache={},
                    effect_diagnostics_out=[],
                )
                selections.append(selection)
                records: list[dict[str, object]] = []
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=records,
                    allow_payload_identity_synthesis=False,
                )
                assert len(ops) == 1
                assert str(ops[0].action) == "text_patch"
                assert ops[0].target.path == (("section", "103za"), ("paragraph", label))
                assert ops[0].text_patch is not None
                assert ops[0].text_patch.selector.match_text == "or"
                assert not [row for row in records if row.get("blocking")]
                assert any(
                    row.get("rule_id")
                    == "uk_effect_child_qualified_final_word_omission_target_refined"
                    for row in records
                )
        finally:
            for selection in selections:
                evict_source_root_caches(selection.source_context.root)


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2020_17_schedule_item_alias_omissions_replay() -> None:
    """``paragraph (a)`` in these source rows names an enacted ``item:a``."""
    from farchive import Farchive

    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor

    expected = {
        "key-59531284e1d16ef615de0e2d63557048": (
            "schedule-6-paragraph-18-4-a",
            (
                ("schedule", "6"),
                ("paragraph", "18"),
                ("subparagraph", "4"),
                ("item", "a"),
            ),
            "not less than 2 hours in any day, ",
        ),
        "key-24ed005f243793e0ef999a498a26894e": (
            "schedule-21-paragraph-4-1-b",
            (
                ("schedule", "21"),
                ("paragraph", "4"),
                ("subparagraph", "1"),
                ("item", "b"),
            ),
            "the offence falls within sub-paragraph (2), ",
        ),
        "key-0b0f659b6072e517f3af0400bbf92bee": (
            "schedule-9-paragraph-9-4-a",
            (
                ("schedule", "9"),
                ("paragraph", "9"),
                ("subparagraph", "4"),
                ("item", "a"),
            ),
            "not less than 2 hours in any day, ",
        ),
    }
    enacted_url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/2020/17", archive)
        }
        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            "ukpga/2020/17",
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir
        executor = UKReplayExecutor(base)
        selections = []
        try:
            for effect_id in expected:
                effect = effects[effect_id]
                selection = select_source_for_effect(
                    effect=effect,
                    archive=archive,
                    applicability_mode="effective_date_plus_feed_applied",
                    extraction_cache={},
                    enacted_extraction_cache={},
                    effect_diagnostics_out=[],
                )
                selections.append(selection)
                records: list[dict[str, object]] = []
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=records,
                    allow_payload_identity_synthesis=False,
                )
                assert len(ops) == 1
                assert ops[0].target.path == expected[effect_id][1]
                assert not [row for row in records if row.get("blocking")]
                executor.apply_op(ops[0])
        finally:
            for selection in selections:
                evict_source_root_caches(selection.source_context.root)

        by_id = {}
        stack = [*executor.statute.supplements]
        while stack:
            node = stack.pop()
            node_id = str(node.attrs.get("id") or "")
            if node_id in {node_id for node_id, _, _ in expected.values()}:
                by_id[node_id] = node.text or ""
            stack.extend(reversed(node.children))
        assert by_id == {node_id: text for node_id, _, text in expected.values()}
