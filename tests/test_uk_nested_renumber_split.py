"""Typed UK nested-renumber/sentence-split regressions."""

from typing import Any

from lxml import etree as ET
import pytest

from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline import compile_timelines
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.uk_amendment_replay import replay_uk_ops
from lawvm.uk_legislation.uk_grafter import _LEG_NS, parse_uk_statute_ir_bytes

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def _effect(*, effect_id: str = "uk-test-nested-renumber") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="s. 90 renumbered as s. 90(1)(a)(b)",
        applied=True,
        requires_applied=True,
        modified="1998-07-31",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 90(1)(a)(b)",
        affecting_uri="/id/ukpga/1998/36",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1998",
        affecting_number="36",
        affecting_provisions="s. 33(2)",
        affecting_title="Finance Act 1998",
        in_force_dates=[{"date": "1998-07-31", "applied": "true", "prospective": "false"}],
    )

def _source_xml(*, anchor: str = "and", labels: str = "a after") -> ET._Element:
    del labels  # kept explicit at the callsite only to make the grammar witness readable
    return ET.fromstring(
        f"""
        <P2 xmlns="{_LEG_NS}">2 At the beginning there shall be inserted “(1)” and
        in the subsection (1) so formed— a after “Interest payable under this Part of this Act”
        there shall be inserted “(a)”; and b after “{anchor}” there shall be inserted “(b)”.
        </P2>
        """
    )

def _base(text: str = "Interest payable under this Part of this Act shall be paid without any deduction of income tax and shall not be allowed as a deduction in computing any income, profits or losses for any tax purposes.") -> IRStatute:
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="90",
                    text=text,
                    children=(
                        IRNode(
                            kind=IRNodeKind.HEADING,
                            text="Disallowance of relief for interest on tax",
                        ),
                    ),
                ),
            ),
        ),
    )

def test_nested_renumber_lowers_one_typed_split_op_and_observation() -> None:
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source_xml(),
        lowering_rejections_out=lowering,
    )

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.RENUMBER
    assert op.payload is None
    assert op.text_split is not None
    assert op.destination == LegalAddress(
        path=(("section", "90"), ("subsection", "1"))
    )
    assert [child.label for child in op.text_split.children] == ["a", "b"]
    assert op.text_split.children[0].end_selector is not None
    assert op.text_split.children[0].end_selector.match_text == "and"
    assert any(
        row.get("rule_id") == "uk_effect_nested_renumber_split_lowered"
        and row.get("blocking") is False
        for row in lowering
    )
    assert all(row.get("rule_id") != "uk_effect_instruction_text_payload_rejected" for row in lowering)

def test_nested_renumber_split_replays_wrapper_and_lettered_paragraphs() -> None:
    ops = compile_effect_to_ir_ops(_effect(), _source_xml())
    events: list[MutationEvent] = []
    adjudications: list[Any] = []
    result = replay_uk_ops(
        _base(),
        ops,
        mutation_events_out=events,
        adjudications_out=adjudications,
    )
    section = result.body.children[0]
    assert section.text == ""
    subsection = next(child for child in section.children if child.label == "1")
    assert subsection.text == "Interest payable under this Part of this Act"
    assert [(child.kind, child.label) for child in subsection.children] == [
        (IRNodeKind.PARAGRAPH, "a"),
        (IRNodeKind.PARAGRAPH, "b"),
    ]
    assert subsection.children[0].text.endswith("and")
    assert subsection.children[1].text.startswith("shall not be allowed")
    assert any(item.kind == "uk_replay_nested_renumber_split_applied" for item in adjudications)
    assert any(
        event.helper == "_apply_nested_text_split_renumber"
        and event.renumbered_paths
        for event in events
    )

def test_nested_renumber_split_preimage_failure_is_blocking_and_non_mutating() -> None:
    ops = compile_effect_to_ir_ops(_effect(), _source_xml())
    adjudications: list[Any] = []
    base = _base(text="A sentence with no proved source anchors.")
    result = replay_uk_ops(base, ops, adjudications_out=adjudications)
    assert result.body == base.body
    assert any(
        item.kind == "uk_replay_nested_renumber_split_preimage_gap" and item.blocking
        for item in adjudications
    )

def test_nested_renumber_split_timeline_roots_destination_and_children() -> None:
    ops = compile_effect_to_ir_ops(_effect(), _source_xml())
    op = ops[0]
    assert op.destination is not None
    destination = op.destination
    event = TemporalEvent(
        event_id="uk-test-nested-renumber-commence",
        kind="commence",
        scope=TemporalScope(
            target_statute="ukpga/1970/9",
            exact_addresses=(destination,),
        ),
        effective="1998-07-31",
        group_id=op.group_id,
        activation_rule=ActivationRule(kind="fixed_date", effective_date="1998-07-31"),
    )
    issues: list[Any] = []
    timelines = compile_timelines(
        _base(),
        ops,
        base_date="1970-01-01",
        temporal_events=(event,),
        issue_sink=issues,
    )
    assert destination in timelines
    destination_version = timelines[destination].versions[-1]
    assert destination_version.content is not None
    assert destination_version.content.kind is IRNodeKind.SUBSECTION
    assert [child.label for child in destination_version.content.children] == ["a", "b"]
    assert LegalAddress(path=destination.path + (("paragraph", "a"),)) in timelines
    assert not any(issue.kind == "renumber_text_split_preimage_gap" for issue in issues)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_1998_36_nested_renumber_source_is_lowered_and_replayed() -> None:
    effect_id = "key-d23687270d98614921c3503c1ae7b055"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering: list[dict[str, Any]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=lowering,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
        assert len(ops) == 1
        assert ops[0].text_split is not None
        assert not any(
            row.get("rule_id") == "uk_effect_instruction_text_payload_rejected"
            for row in lowering
        )
        base_bytes = archive.get(
            "https://www.legislation.gov.uk/ukpga/1970/9/enacted/data.xml"
        )
        assert base_bytes
        base = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
        )
        replayed = replay_uk_ops(base, ops)
        def find_section(node: IRNode) -> IRNode:
            if node.kind is IRNodeKind.SECTION and node.label == "90":
                return node
            for child in node.children:
                try:
                    return find_section(child)
                except StopIteration:
                    continue
            raise StopIteration

        section = find_section(replayed.body)
        subsection = next(child for child in section.children if child.label == "1")
        assert [child.label for child in subsection.children] == ["a", "b"]
