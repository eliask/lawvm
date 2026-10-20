"""Real UK witnesses for source-owned paragraph target refinement."""

from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import FacetKind
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.source_context import evict_source_root_caches

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def _contains_ir_path(node: IRNode, path: tuple[tuple[str, str], ...]) -> bool:
    """Return whether one descendant chain has the requested kind/label path."""
    if not path:
        return True
    for child in node.children:
        if child.kind.value == path[0][0] and child.label == path[0][1]:
            if _contains_ir_path(child, path[1:]):
                return True
    return False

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
def test_real_2020_1_definition_range_to_end_child_lowers_from_parent_context() -> None:
    """The 2020/1 ``(d)(ii)`` row gets its definition term from its source parent."""
    from farchive import Farchive

    effect_id = "key-9bfe268fb822fac44c6ce619c5968c13"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/1978/30", archive)
        }
        effect = effects[effect_id]
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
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
            assert ops[0].target.path == (("schedule", "1"),)
            assert ops[0].text_patch is not None
            assert ops[0].text_patch.selector.match_text == (
                f"TEXT_IN_DEFINITION_The Treaties{US}FROM{US}its repeal{US}TO_END"
            )
            assert ops[0].text_patch.replacement == "IP completion day"
            assert not [row for row in records if row.get("blocking")]
            assert any(
                row.get("rule_id")
                == "uk_effect_source_parent_definition_range_to_end_text_patch"
                and row.get("source_parent_id") == "schedule-5-paragraph-12-d"
                for row in records
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2020_1_appropriate_place_definition_entry_lowers_and_replays() -> None:
    """The Windsor Framework definition insert reaches the typed list carrier."""
    from farchive import Farchive

    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
    from lawvm.uk_legislation.replay_executor import replay_uk_ops

    statute_id = "ukpga/2020/1"
    effect_id = "key-18f0789c3464299109b8a58d01edacee"
    enacted_url = f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml"

    def _find_section_39_subsection_one(node: IRNode) -> IRNode | None:
        if node.attrs.get("id") == "section-39-1":
            return node
        for child in node.children:
            found = _find_section_39_subsection_one(child)
            if found is not None:
                return found
        return None

    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive(statute_id, archive)
        }
        effect = effects[effect_id]
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            lowering_records: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_records,
                allow_payload_identity_synthesis=False,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

        assert len(ops) == 1
        assert ops[0].text_patch is not None
        assert ops[0].text_patch.selector.match_text == (
            "TEXT_APPROPRIATE_DEFINITION_ENTRY_Windsor Framework"
        )
        assert not [row for row in lowering_records if row.get("blocking")]

        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            statute_id,
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir
        before = _find_section_39_subsection_one(base.body)
        assert before is not None
        assert "Windsor Framework" not in {
            str(child.attrs.get("definition_term") or "") for child in before.children
        }

        adjudications = []
        replayed = replay_uk_ops(base, ops, adjudications_out=adjudications)
        after = _find_section_39_subsection_one(replayed.body)
        assert after is not None
        terms = [str(child.attrs.get("definition_term") or "") for child in after.children]
        assert terms.index("Windsor Framework") == terms.index("withdrawal agreement") - 1
        inserted = next(
            child for child in after.children if child.attrs.get("definition_term") == "Windsor Framework"
        )
        assert inserted.text == (
            "“ Windsor Framework ” means the part of the withdrawal agreement "
            "known as the Windsor Framework by virtue of Joint Declaration No. 1/2023 "
            "of 24 March 2023 made between the EU and the United Kingdom in the Joint "
            "Committee established by the withdrawal agreement;"
        )
        assert any(
            item.kind == "uk_replay_appropriate_place_definition_entry_insert_resolved"
            and item.blocking is False
            for item in adjudications
        )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2022_35_offence_definition_schedule_entry_insert_replays() -> None:
    """The 2022/35 entry insert resolves the enacted post-child tail anchor."""
    from farchive import Farchive

    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor

    effect_id = "key-2b9d4291fbcb1df35c6bc8dded16a83b"
    statute_id = "ukpga/1978/30"
    enacted_url = f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effect = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive(statute_id, archive)
        }[effect_id]
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            lowering_records: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_records,
                allow_payload_identity_synthesis=False,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

        assert len(ops) == 1
        assert ops[0].target.path == (("schedule", "1"),)
        assert not [row for row in lowering_records if row.get("blocking")]

        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            statute_id,
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir
        adjudications = []
        executor = UKReplayExecutor(base, adjudications_out=adjudications)
        executor.apply_op(ops[0])

        offence_group = next(
            child
            for child in executor.statute.supplements[0].children
            if "offences" in (child.text or "").lower()
        )
        assert [child.kind.value for child in offence_group.children] == [
            "item",
            "item",
            "item",
            "schedule_entry",
            "schedule_entry",
        ]
        assert offence_group.children[-1].text.startswith(
            "In relation to a term of imprisonment in respect of an offence"
        )
        assert any(
            row.kind == "uk_replay_schedule_list_entry_offence_definition_anchor_resolved"
            and row.blocking is False
            for row in adjudications
        )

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

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2020_17_schedule_repeal_precedes_heading_snapshot() -> None:
    """A descendant repeal must not leave an ancestor heading snapshot stale."""
    from farchive import Farchive

    from lawvm.uk_legislation.replay_executor import replay_uk_ops
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
    from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

    statute_id = "ukpga/2020/17"
    enacted_url = f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = parse_uk_statute_ir_bytes(
            enacted_bytes,
            statute_id=statute_id,
            version_label="enacted",
            source_path=enacted_url,
        )
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            statute_id,
            archive=archive,
            allow_metadata_backfill=False,
            allow_metadata_only_effects=False,
            authority_mode="source_text_only",
        )
        heading_ops = [
            op
            for op in ops
            if op.target.special is FacetKind.HEADING
            and tuple(op.target.path) == (("schedule", "10"),)
        ]
        repeal_ops = [
            op
            for op in ops
            if tuple(op.target.path)
            == (("schedule", "10"), ("paragraph", "21"))
        ]
        assert len(heading_ops) == 1
        assert len(repeal_ops) == 1
        assert repeal_ops[0].sequence < heading_ops[0].sequence

        snapshots = []
        replay_uk_ops(
            base,
            ops,
            allow_oracle_alignment=False,
            lo_ops_out=snapshots,
        )
        heading_snapshot = next(
            snapshot
            for snapshot in snapshots
            if snapshot.sequence == heading_ops[0].sequence
            and tuple(snapshot.target.path) == (("schedule", "SCHEDULE 10"),)
        )
        assert heading_snapshot.payload is not None
        assert not _contains_ir_path(
            heading_snapshot.payload,
            (("part", "PART 4"), ("paragraph", "21")),
        )
