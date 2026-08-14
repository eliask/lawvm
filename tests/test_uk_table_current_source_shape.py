"""UK table-row lowering for the current XML sibling-list source shape.

The current and enacted legislation.gov.uk lanes encode the same table-column
insert differently.  This test keeps the current-lane recovery source-owned:
direct ``P2para`` siblings are admitted only as a complete typed list, while a
mixed/flat payload remains a residual.
"""

from __future__ import annotations

import json
from pathlib import Path

from farchive import Farchive
from lxml import etree as ET
import pytest

from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import (
    UKAffectingSourceContext,
    evict_source_root_caches,
)
from lawvm.uk_legislation.table_selectors import _uk_column_entry_list_row_payload
from lawvm.uk_legislation.table_selectors import _uk_table_entry_row_insert_selector
from lawvm.uk_legislation.table_selectors import source_table_context_boundary_detail
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.replay_table_geometry import resolve_uk_table_entry_row_insert_index
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.mutation_accounting import check_mutation_accounting
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.semantic_types import StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.provenance_notes import NOTE_TABLE_ROW_INSERT_SELECTOR
from lawvm.uk_legislation.table_selectors import (
    UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID,
)


_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive"
_EFFECT_ID = "key-8ee2a82b59db2938ab6938fe89db2901"


def test_direct_p2para_table_payload_rejects_mixed_children() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P3 id="current-shape">
            <P3para>
              <Text>at the end insert—</Text>
              <BlockAmendment>
                <P2para><Text>First entry.</Text></P2para>
                <Para><Text>Unowned mixed payload.</Text></Para>
              </BlockAmendment>
            </P3para>
          </P3>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if el.get("id") == "current-shape")
    assert _uk_column_entry_list_row_payload(
        extracted,
        source_root=root,
        column_index=1,
    ) is None


def test_real_finance_2010_inserted_2za_keeps_following_table_payload() -> None:
    """The enacted source owns the table under 2ZA even when current XML flattens it."""
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == "key-f800e04a9c80295ce28951ab5d4a3950"
        )
        extraction_cache: dict[str, UKAffectingSourceContext] = {}
        enacted_extraction_cache: dict[str, UKAffectingSourceContext] = {}
        diagnostics: list[dict[str, object]] = []
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache=extraction_cache,
            enacted_extraction_cache=enacted_extraction_cache,
            effect_diagnostics_out=diagnostics,
        )
        try:
            assert selection.source_context.authority_layer == "AFFECTING_ACT_ENACTED_TEXT"
            assert any(
                row.get("rule_id")
                == "uk_affecting_act_current_embedded_table_gap_enacted_source_selected"
                for row in diagnostics
            )
            lowering: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering,
            )
            two_za = next(op for op in ops if op.target.path[-1][1] == "2za")
            assert two_za.payload is not None
            table = next(child for child in two_za.payload.children if child.kind.value == "table")
            assert len(table.children) == 7
            assert not any(row.get("blocking") for row in lowering)
        finally:
            for context in (*extraction_cache.values(), *enacted_extraction_cache.values()):
                evict_source_root_caches(context.root)


def test_non_table_provision_blocks_outer_part_table_context() -> None:
    """An unrelated Part-level table clause must not reroute a child insert."""
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Part id="part-10">
            <P1group id="part-10-group">
              <Text>TMA 1970 73 In section 98 (penalties), in the Table—
              a omit the first entry and b omit the second entry.</Text>
              <P1 id="paragraph-74"><Pnumber>74</Pnumber><P1para>
                <Text>In section 100(2), insert at the end</Text>
                <BlockAmendment><Text>or</Text><P3><Pnumber>g</Pnumber>
                  <P3para><Text>Schedule 36 to the Finance Act 2008.</Text></P3para>
                </P3></BlockAmendment>
              </P1para></P1>
            </P1group>
          </Part>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "BlockAmendment")
    effect = UKEffectRecord(
        effect_id="uk_test_outer_part_table_context_boundary",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2008-07-21",
        affected_uri="/id/ukpga/1970/9/section/100/subsection/2/paragraph/g",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 100(2)(g) and word",
        affecting_uri="/id/ukpga/2008/9",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2008",
        affecting_number="9",
        affecting_provisions="Sch. 36 para. 74",
        affecting_title="Finance Act 2008",
        in_force_dates=[{"date": "2008-07-21", "prospective": "false"}],
    )
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )

    assert len(ops) == 1
    assert str(ops[0].action) == "insert"
    assert ops[0].payload is not None
    assert str(ops[0].payload.kind) == "paragraph"
    assert ops[0].payload.label == "g"
    assert ops[0].payload.text == "Schedule 36 to the Finance Act 2008."
    assert not any("table_row_insert_selector:" in tag for tag in ops[0].provenance_tags)
    assert any(
        row.get("rule_id")
        == "uk_effect_table_source_parent_context_bounded_at_nearest_non_table_provision"
        and row.get("blocking") is False
        for row in records
    )
    first_detail = source_table_context_boundary_detail(
        extracted_el=extracted,
        source_root=root,
    )
    second_detail = source_table_context_boundary_detail(
        extracted_el=extracted,
        source_root=root,
    )
    assert first_detail is not None
    assert second_detail == first_detail
    assert second_detail is not first_detail


def test_inserted_section_does_not_inherit_outer_definition_context() -> None:
    """A complete section payload must not borrow a sibling definition edit."""
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Part id="part-outer">
            <Text>In subsection (9), after the definition of “foreign plantation”,
            there were inserted— “gas undertaking” means an undertaking.</Text>
            <P1 id="section-188"><Pnumber>188</Pnumber><P1para>
              <Text>Immediately before section 29 there shall be inserted the following section—</Text>
              <BlockAmendment>
                <P1 id="section-28a"><Pnumber>28A</Pnumber><P1para>
                  <Text>Amendment of self-assessment where enquiries made.</Text>
                </P1para></P1>
              </BlockAmendment>
            </P1para></P1>
          </Part>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "BlockAmendment")
    effect = UKEffectRecord(
        effect_id="uk_test_outer_definition_context_boundary",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="1994-05-03",
        affected_uri="/id/ukpga/1970/9/section/28a",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 28A",
        affecting_uri="/id/ukpga/1994/9",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1994",
        affecting_number="9",
        affecting_provisions="s. 188",
        affecting_title="Finance Act 1994",
        in_force_dates=[{"date": "1994-05-03", "prospective": "false"}],
    )
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )

    assert len(ops) == 1
    assert str(ops[0].action) == "insert"
    assert ops[0].payload is not None
    assert str(ops[0].payload.kind) == "section"
    assert ops[0].payload.label == "28A"
    assert not any(
        row.get("rule_id") == "uk_effect_source_carried_definition_entry_insert_text_patch"
        for row in records
    )


def test_parent_table_column_end_insert_requires_exact_table_sentence() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="section-140"><Pnumber>140</Pnumber><P1para>
            <Text>At the end of the second column of the Table in section 98(5) add—</Text>
            <BlockAmendment>
              <P2para><Text>Section 106 of FA 2006.</Text></P2para>
              <P2para><Text>Section 116 of FA 2006.</Text></P2para>
            </BlockAmendment>
          </P1para></P1>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if el.tag.endswith("BlockAmendment"))
    selector = _uk_table_entry_row_insert_selector(
        target_ref="s. 98(5)",
        target=_parse_affected_target("s. 98(5)"),
        extracted_text=" ".join(str(part) for part in extracted.itertext()),
        extracted_el=extracted,
        source_root=root,
    )
    assert selector is not None
    assert selector["source_parent_mode"] == "table_column_end_insert"
    assert selector["source_payload_shape"] == "direct_p2para_list"
    assert selector["column_index"] == 2
    assert selector["source_parent_instruction"].endswith("add—")


def test_whole_table_end_insert_requires_owned_table_payload() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="section-284-8"><Pnumber>284</Pnumber><P1para>
            <Text>In subsection (2ZA), at the end of the table add—</Text>
            <BlockAmendment><Tabular><table cols="2"><tbody><tr>
              <td>A failure</td><td>The first day.</td>
            </tr></tbody></table></Tabular></BlockAmendment>
          </P1para></P1>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "BlockAmendment")
    selector = _uk_table_entry_row_insert_selector(
        target_ref="s. 98C(2ZA) table",
        target=_parse_affected_target("s. 98C(2ZA) table"),
        extracted_text=(
            "In subsection (2ZA), at the end of the table add— "
            + " ".join(str(part) for part in extracted.itertext())
        ),
        extracted_el=extracted,
        source_root=root,
    )
    assert selector is not None
    assert selector["selector_mode"] == "table_final_entry"
    assert selector["source_payload_mode"] == "table_rows"

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(IRNode(kind=IRNodeKind.CELL, text="existing"),),
            ),
        ),
    )
    resolution = resolve_uk_table_entry_row_insert_index(
        IRNode(kind=IRNodeKind.SUBSECTION, children=(table,)),
        {**selector, "source_names_table": False},
    )
    assert resolution.table is table
    assert resolution.insert_index == 1


def test_appropriate_place_table_insert_stays_unresolved() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="section-1"><Pnumber>1</Pnumber><P1para>
            <Text>In the first column of the table insert at the appropriate place—</Text>
            <BlockAmendment><Para><Text>Section 169G(2).</Text></Para></BlockAmendment>
          </P1para></P1>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "BlockAmendment")
    selector = _uk_table_entry_row_insert_selector(
        target_ref="s. 98 Table",
        target=_parse_affected_target("s. 98 Table"),
        extracted_text="In the first column of the table insert at the appropriate place— Section 169G(2).",
        extracted_el=extracted,
        source_root=root,
    )
    assert selector is None


def _synthetic_table_note_effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="key-synthetic-table-note",
        effect_type="words inserted",
        applied=True,
        requires_applied=True,
        modified="2007-04-06",
        affected_uri="http://www.legislation.gov.uk/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 98",
        affecting_uri="http://www.legislation.gov.uk/id/ukpga/2007/3",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2007",
        affecting_number="3",
        affecting_provisions="Sch. 1 para. 260(10)",
        affecting_title="Income Tax Act 2007",
        in_force_dates=[{"date": "2007-04-06", "applied": "true", "prospective": "false"}],
    )


def _synthetic_table_note_source(text: str) -> ET._Element:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P2 id="synthetic-source"><Pnumber>10</Pnumber><P2para>
            <Text>{text}</Text>
          </P2para></P2>
        </Legislation>
        """
    )
    return root


def test_table_note_after_final_paragraph_is_a_typed_structural_insert() -> None:
    root = _synthetic_table_note_source(
        "After the paragraph at the end of the Table insert— "
        "<InlineAmendment>“A source-owned note.”</InlineAmendment>"
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "P2")
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _synthetic_table_note_effect(),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
    )
    assert len(ops) == 1
    assert str(ops[0].action) == "insert"
    assert ops[0].payload is not None
    assert str(ops[0].payload.kind) == "paragraph"
    assert ops[0].payload.text == "A source-owned note."
    assert any(
        row.get("rule_id") == "uk_effect_table_note_after_final_paragraph_insert"
        and row.get("blocking") is False
        for row in records
    )


def test_table_note_appropriate_place_does_not_match_the_final_table_rule() -> None:
    root = _synthetic_table_note_source(
        "After the paragraph at the end of the Table insert at the appropriate place— "
        "<InlineAmendment>“Do not guess this placement.”</InlineAmendment>"
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "P2")
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _synthetic_table_note_effect(),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
    )
    assert not ops
    assert not any(
        row.get("rule_id") == "uk_effect_table_note_after_final_paragraph_insert"
        for row in records
    )
    assert any(
        row.get("rule_id") == "uk_effect_appropriate_place_insert_rejected"
        and row.get("blocking") is True
        for row in records
    )


def _synthetic_following_entries_source() -> tuple[ET._Element, ET._Element]:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P2 id="source-following-entries"><Pnumber>3</Pnumber><P2para>
            <Text>In the second column of the Table in section 98 of the Management Act
            (penalties in respect of certain information provisions), for the entry
            relating to section 552 of the Taxes Act 1988 there shall be substituted
            the following entries—</Text>
            <BlockAmendment id="source-following-entries-payload">
              <Text>section 552(1) to (4);regulations under section 552(4A);</Text>
            </BlockAmendment>
          </P2para></P2>
        </Legislation>
        """
    )
    extracted = next(
        element
        for element in root.iter()
        if element.get("id") == "source-following-entries-payload"
    )
    return root, extracted


def _synthetic_following_entries_effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="key-synthetic-following-entries",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="1995-03-01",
        affected_uri="http://www.legislation.gov.uk/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 98 Table",
        affecting_uri="http://www.legislation.gov.uk/id/ukpga/1995/4",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1995",
        affecting_number="4",
        affecting_provisions="s. 57(3)",
        affecting_title="Finance Act 1995",
        in_force_dates=[{"date": "1995-03-01"}],
    )


def test_following_entries_direct_text_payload_lowers_as_typed_column_rows() -> None:
    root, extracted = _synthetic_following_entries_source()
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _synthetic_following_entries_effect(),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )
    assert len(ops) == 1
    op = ops[0]
    assert str(op.action) == "replace"
    assert op.payload is not None
    assert str(op.payload.kind) == "table"
    assert op.payload.attrs["source_payload_shape"] == "direct_text_following_entries"
    assert op.payload.attrs["source_column_only"] == "true"
    assert op.payload.attrs["source_column_index"] == "2"
    assert op.payload.attrs["relating_texts"] == ("section 552",)
    assert len(op.payload.children) == 2
    assert [row.children[1].text for row in op.payload.children] == [
        "section 552(1) to (4);",
        "regulations under section 552(4A);",
    ]
    assert all(row.children[0].text == "" for row in op.payload.children)
    assert any(
        row.get("reason_code") == "explicit_table_entry_row_replace_selector"
        and row.get("blocking") is False
        and row.get("source_column_only") is True
        for row in records
    )
    assert not any(
        row.get("rule_id") == "uk_effect_source_payload_without_instruction_context_rejected"
        for row in records
    )


def test_following_entries_column_rows_preserve_non_target_preimage_cells() -> None:
    root, extracted = _synthetic_following_entries_source()
    op = compile_effect_to_ir_ops(
        _synthetic_following_entries_effect(),
        extracted,
        source_root=root,
        allow_payload_identity_synthesis=False,
    )[0]
    source_row = IRNode(
        kind=IRNodeKind.ROW,
        children=(
            IRNode(kind=IRNodeKind.CELL, text="section 605(1), (2), (3)(b) and (4);"),
            IRNode(kind=IRNodeKind.CELL, text="section 552;"),
        ),
    )
    table = IRNode(kind=IRNodeKind.TABLE, children=(source_row,))
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="98", children=(table,)),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    mutation_events: list[MutationEvent] = []
    executor = UKReplayExecutor(
        statute,
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
    )
    executor.apply_op(op)
    replayed_table = executor.statute.body.children[0].children[0]
    assert len(replayed_table.children) == 2
    first_row, second_row = replayed_table.children
    assert first_row.children[0].text == "section 605(1), (2), (3)(b) and (4);"
    assert first_row.children[0].attrs["rowspan"] == "2"
    assert first_row.children[1].text == "section 552(1) to (4);"
    assert len(second_row.children) == 1
    assert second_row.children[0].text == "regulations under section 552(4A);"
    assert any(
        item.kind == "uk_effect_table_entry_row_replace"
        and item.blocking is False
        and item.detail.get("source_column_preservation_rule_id")
        == "uk_replay_table_entry_row_replace_preserve_non_target_columns"
        for item in adjudications
    )
    assert len(mutation_events) == 1
    assert mutation_events[0].outcome == "source_column_table_rows_replaced"
    assert not any(
        row.startswith("REPLAY_UNKNOWN_MUTATION_OUTCOME")
        for row in check_mutation_accounting(mutation_events)
    )


def test_following_entries_column_rows_block_duplicate_source_anchor() -> None:
    root, extracted = _synthetic_following_entries_source()
    op = compile_effect_to_ir_ops(
        _synthetic_following_entries_effect(),
        extracted,
        source_root=root,
        allow_payload_identity_synthesis=False,
    )[0]
    duplicate_rows = tuple(
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text=f"section 605({index});"),
                IRNode(kind=IRNodeKind.CELL, text="section 552;"),
            ),
        )
        for index in (1, 2)
    )
    table = IRNode(kind=IRNodeKind.TABLE, children=duplicate_rows)
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="98",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),
                    ),
                ),
            ),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(op)
    assert any(
        item.kind == "uk_replay_table_entry_row_replace_unresolved"
        and item.blocking is True
        and item.detail.get("reason_code") == "entry_not_unique"
        for item in adjudications
    )


def test_following_entries_context_requires_exact_source_parent_grammar() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P2 id="source-following-negative"><P2para>
            <Text>In the second column of the Table in section 98, for the entry
            relating to section 552 substitute—</Text>
            <BlockAmendment id="source-following-negative-payload">
              <Text>section 552(1) to (4);regulations under section 552(4A);</Text>
            </BlockAmendment>
          </P2para></P2>
        </Legislation>
        """
    )
    extracted = next(
        element
        for element in root.iter()
        if element.get("id") == "source-following-negative-payload"
    )
    records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        _synthetic_following_entries_effect(),
        extracted,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )
    assert not ops
    assert any(
        row.get("rule_id") == "uk_effect_source_payload_without_instruction_context_rejected"
        and row.get("blocking") is True
        for row in records
    )


def test_table_note_replay_requires_one_final_table_and_inserts_actual_parent_sibling() -> None:
    root = _synthetic_table_note_source(
        "After the paragraph at the end of the Table insert— "
        "<InlineAmendment>“A source-owned note.”</InlineAmendment>"
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "P2")
    op = compile_effect_to_ir_ops(
        _synthetic_table_note_effect(), extracted, source_root=root
    )[0]
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(IRNode(kind=IRNodeKind.ROW),),
    )
    parent = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="3",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, text="base"), table),
    )
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="98", children=(parent,)),),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(op)
    children = executor.statute.body.children[0].children[0].children
    assert [str(child.kind) for child in children] == ["paragraph", "table", "paragraph"]
    assert children[-1].text == "A source-owned note."
    assert any(
        item.kind == "uk_replay_table_note_after_final_paragraph_insert_resolved"
        and item.blocking is False
        for item in adjudications
    )


def test_table_note_replay_keeps_ambiguous_table_shape_blocked() -> None:
    root = _synthetic_table_note_source(
        "After the paragraph at the end of the Table insert— "
        "<InlineAmendment>“A source-owned note.”</InlineAmendment>"
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "P2")
    op = compile_effect_to_ir_ops(
        _synthetic_table_note_effect(), extracted, source_root=root
    )[0]
    table_one = IRNode(kind=IRNodeKind.TABLE, children=(IRNode(kind=IRNodeKind.ROW),))
    table_two = IRNode(kind=IRNodeKind.TABLE, children=(IRNode(kind=IRNodeKind.ROW),))
    parent = IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table_one, table_two))
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="98", children=(parent,)),),
        ),
        supplements=(),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(op)
    assert len(executor.statute.body.children[0].children[0].children) == 2
    assert any(
        item.kind == "uk_replay_table_note_table_not_unique" and item.blocking is True
        for item in adjudications
    )


def test_parent_column_entry_following_entry_direct_text_is_typed_selector() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P3 id="following-entry">
            <Pnumber>a</Pnumber><P3para>
              <Text>after the entry in the first column relating to paragraph 14(5)
              of Schedule 15 to the Taxes Act 1988 there shall be inserted the
              following entry—</Text>
              <BlockAmendment><Text>Schedule 15B, paragraph 5(2);</Text></BlockAmendment>
            </P3para>
          </P3>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "BlockAmendment")
    selector = _uk_table_entry_row_insert_selector(
        target_ref="s. 98 Table",
        target=_parse_affected_target("s. 98 Table"),
        extracted_text=" ".join(str(part) for part in next(
            el for el in root.iter() if _tag_name(el) == "P3para"
        ).itertext()),
        extracted_el=extracted,
        source_root=root,
    )
    assert selector is not None
    assert selector["selector_mode"] == "column_entry"
    assert selector["column_index"] == 1
    assert selector["relating_text"] == "paragraph 14(5) of Schedule 15 to the Taxes Act 1988"
    assert selector["source_payload_shape"] == "direct_text_following_entry"


def test_parent_column_final_following_entry_direct_text_is_typed_selector() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P3 id="column-final-following-entry">
            <Pnumber>a</Pnumber><P3para>
              <Text>At the end of the second column of the table there shall be
              inserted the following entry—</Text>
              <BlockAmendment><Text>regulations under section 73;</Text></BlockAmendment>
            </P3para>
          </P3>
        </Legislation>
        """
    )
    extracted = next(el for el in root.iter() if _tag_name(el) == "BlockAmendment")
    selector = _uk_table_entry_row_insert_selector(
        target_ref="s. 98 Table",
        target=_parse_affected_target("s. 98 Table"),
        extracted_text=" ".join(
            str(part)
            for part in next(el for el in root.iter() if _tag_name(el) == "P3para").itertext()
        ),
        extracted_el=extracted,
        source_root=root,
    )
    assert selector is not None
    assert selector["selector_mode"] == "column_final_entry"
    assert selector["column_index"] == 2
    assert selector["source_payload_shape"] == "direct_text_following_entry"


def _typed_target_table_carrier_selector() -> dict[str, object]:
    """Return a source-shaped selector whose table authority is the typed target."""
    return {
        "rule_id": "uk_effect_table_entry_row_insert",
        "selector_mode": "entry_group_heading",
        "direction": "after",
        "column_index": 1,
        "entry_index": 1,
        "relating_text": "section 228 of TIOPA 2010",
        "source_relating_text": "section 228 of TIOPA 2010",
        "inserted_text": "Regulations under paragraph 16 of Schedule 18 to the Finance Act 2011",
        "table_label": "",
        "source_names_table": False,
        "original_target": "section:98/subsection:table",
        "target_ref": "s. 98 Table",
        "allow_unique_descendant_table": True,
        "table_carrier_recovery_rule": "uk_replay_table_carrier_unique_descendant_table",
        "table_carrier_source": "typed_effect_target",
        "table_carrier_rule_id": UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID,
        "source_table_alias_rule_id": "uk_replay_table_entry_row_source_alias_resolved",
        "source_table_alias_match_mode": "statutory_citation_prefix",
        "source_table_alias_match_stem": "section 228",
        "source_table_alias_normalized_text": "section 228 of TIOPA 2010",
    }


def _table_row(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.ROW,
        children=(IRNode(kind=IRNodeKind.CELL, text=text),),
    )


def test_typed_target_table_carrier_replay_proves_one_descendant_table() -> None:
    selector = _typed_target_table_carrier_selector()
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(_table_row("section 228 of TIOPA 2010"),),
    )
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="3",
        children=(table,),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(subsection,),
    )
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    op = LegalOperation(
        op_id="uk-test-typed-target-table-carrier",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=_table_row("Regulations under paragraph 16 of Schedule 18"),
        provenance_tags=(
            NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector, sort_keys=True),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(op)

    live_table = executor.statute.body.children[0].children[0].children[0]
    assert len(live_table.children) == 2
    assert live_table.children[1].children[0].text == (
        "Regulations under paragraph 16 of Schedule 18"
    )
    assert any(
        item.kind == "uk_effect_table_entry_row_insert"
        and item.blocking is False
        and item.detail.get("table_carrier") == "unique_descendant_table"
        for item in adjudications
    )


def test_typed_target_table_carrier_keeps_ambiguous_descendants_blocked() -> None:
    selector = _typed_target_table_carrier_selector()
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="3",
        children=(
            IRNode(kind=IRNodeKind.TABLE, children=(_table_row("section 228"),)),
            IRNode(kind=IRNodeKind.TABLE, children=(_table_row("section 228"),)),
        ),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(subsection,),
    )
    statute = IRStatute(
        statute_id="ukpga/1970/9",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    op = LegalOperation(
        op_id="uk-test-typed-target-table-carrier-ambiguous",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "98"),)),
        payload=_table_row("must remain unresolved"),
        provenance_tags=(
            NOTE_TABLE_ROW_INSERT_SELECTOR + json.dumps(selector, sort_keys=True),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    executor.apply_op(op)

    live_subsection = executor.statute.body.children[0].children[0]
    assert [len(table.children) for table in live_subsection.children] == [1, 1]
    assert any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        and item.blocking is True
        and item.detail.get("reason_code") == "table_not_unique"
        for item in adjudications
    )


def _tag_name(el: ET._Element) -> str:
    return el.tag.rsplit("}", 1)[-1]


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_ukpga_2005_5_current_p2para_table_insert_lowers() -> None:
    from farchive import Farchive

    archive = Farchive(str(_DB_PATH), readonly=True)
    selection = None
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(item for item in effects if item.effect_id == _EFFECT_ID)
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        assert selection.extracted_el is not None
        assert selection.source_context.root is not None

        lowering_records: list[dict[str, object]] = []
        ops = compile_effect_to_ir_ops(
            effect,
            selection.extracted_el,
            source_root=selection.source_context.root,
            lowering_rejections_out=lowering_records,
            allow_payload_identity_synthesis=False,
        )

        assert len(ops) == 1
        assert ops[0].payload is not None
        assert len(ops[0].payload.children) == 5
        assert [row.children[0].text for row in ops[0].payload.children] == [
            "Section 75(5) of ITTOIA 2005",
            "Section 128 of ITTOIA 2005",
            "Section 305 of ITTOIA 2005",
            "Section 647 of ITTOIA 2005",
            "Regulations under Chapter 3 of Part 6 of ITTOIA 2005",
        ]
        selector_notes = [
            tag for tag in ops[0].provenance_tags if tag.startswith("table_row_insert_selector:")
        ]
        assert selector_notes
        assert '"source_payload_shape": "direct_p2para_list"' in selector_notes[0]
        assert any(
            row.get("rule_id") == "uk_effect_table_entry_row_insert"
            and row.get("blocking") is False
            and row.get("source_payload_shape") == "direct_p2para_list"
            for row in lowering_records
        )
    finally:
        if selection is not None:
            evict_source_root_caches(selection.source_context.root)
        close = getattr(archive, "close", None)
        if callable(close):
            close()


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_source_parent_table_rows_and_grouped_omissions_lower() -> None:
    """Parent-only table instructions must lower through typed selectors."""
    from farchive import Farchive

    effect_ids = (
        "key-12b048e92c9bade8ffb36529afbb07de",  # column end add
        "key-b8b8e7498e4683bec4c7b68b94b3dfa5",  # grouped omit entry
        "key-43939c6066c2faa29919fb9069f5648c",  # omit-following nested row
    )
    archive = Farchive(str(_DB_PATH), readonly=True)
    selections = []
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for effect_id in effect_ids:
            effect = next(item for item in effects if item.effect_id == effect_id)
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
            assert not [row for row in records if row.get("blocking")]
            if effect_id == effect_ids[0]:
                assert ops[0].payload is not None
                assert len(ops[0].payload.children) == 5
            else:
                assert ops[0].text_patch is not None
                assert any(
                    row.get("rule_id")
                    == "uk_effect_source_parent_table_column_entry_omission_text_patch"
                    and row.get("blocking") is False
                    for row in records
                )
    finally:
        for selection in selections:
            evict_source_root_caches(selection.source_context.root)
        close = getattr(archive, "close", None)
        if callable(close):
            close()


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_source_parent_following_entry_direct_text_rows_lower() -> None:
    """A named column + ``following entry`` owns a one-cell row payload."""
    from farchive import Farchive

    effect_ids = (
        "key-dd7ea0430c200b6b1fc20e1b1805d15f",
        "key-789cbea31ae26235ead2c80f91c97177",
        "key-714e0ca1e4150ef2009eaec820aafb8b",
    )
    archive = Farchive(str(_DB_PATH), readonly=True)
    selections = []
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for effect_id in effect_ids:
            effect = next(item for item in effects if item.effect_id == effect_id)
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
            assert not [row for row in records if row.get("blocking")]
            assert ops[0].payload is not None
            assert str(ops[0].payload.kind) == "row"
            selector_notes = [
                tag
                for tag in ops[0].provenance_tags
                if tag.startswith("table_row_insert_selector:")
            ]
            assert selector_notes
            assert '"source_payload_shape": "direct_text_following_entry"' in selector_notes[0]
            assert any(
                row.get("rule_id") == "uk_effect_table_entry_row_insert"
                and row.get("reason_code") == "source_parent_following_entry_direct_text_row"
                and row.get("blocking") is False
                for row in records
            )
    finally:
        for selection in selections:
            evict_source_root_caches(selection.source_context.root)
        close = getattr(archive, "close", None)
        if callable(close):
            close()


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_whole_table_end_row_insert_lowers() -> None:
    """An explicit whole-table end instruction carries a typed Tabular row."""
    from farchive import Farchive

    archive = Farchive(str(_DB_PATH), readonly=True)
    selection = None
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(
            item
            for item in effects
            if item.effect_id == "key-c0774c6219699a4febef2e84943733c0"
        )
        records: list[dict[str, object]] = []
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        ops = compile_effect_to_ir_ops(
            effect,
            selection.extracted_el,
            source_root=selection.source_context.root,
            lowering_rejections_out=records,
            allow_payload_identity_synthesis=False,
        )
        assert len(ops) == 1
        assert ops[0].payload is not None
        assert str(ops[0].payload.kind) == "table"
        assert any(
            row.get("rule_id") == "uk_effect_table_entry_row_insert"
            and row.get("blocking") is False
            and row.get("selector_mode") == "table_final_entry"
            for row in records
        )
        selector_notes = [
            tag
            for tag in ops[0].provenance_tags
            if tag.startswith("table_row_insert_selector:")
        ]
        assert selector_notes
        assert '"selector_mode": "table_final_entry"' in selector_notes[0]
    finally:
        if selection is not None:
            evict_source_root_caches(selection.source_context.root)
        close = getattr(archive, "close", None)
        if callable(close):
            close()


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_structural_section_insert_does_not_inherit_enclosing_part_table_context() -> None:
    """A normal section insert must not be rerouted by an unrelated Part table.

    Finance Act 1994's source fragment for sections 28A/28B is a direct
    structural payload.  The enclosing Part IV contains unrelated table-column
    amendments, so ancestor-wide table recovery must leave these operations on
    the structural insert lane.
    """
    from farchive import Farchive

    effect_ids = (
        ("key-a5f50cc206548fb4800dd84795c67106", "28A"),
        ("key-0509d5c8340194b57b310bd2288e49b6", "28B"),
    )
    archive = Farchive(str(_DB_PATH), readonly=True)
    selections = []
    try:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for effect_id, expected_label in effect_ids:
            effect = next(item for item in effects if item.effect_id == effect_id)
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
                allow_payload_identity_synthesis=True,
            )
            assert len(ops) == 1
            assert str(ops[0].action) == "insert"
            assert ops[0].payload is not None
            assert str(ops[0].payload.kind) == "section"
            assert ops[0].payload.label == expected_label
            assert not any(
                row.get("rule_id") == "uk_effect_table_entry_row_insert"
                for row in records
            )
    finally:
        for selection in selections:
            evict_source_root_caches(selection.source_context.root)
        close = getattr(archive, "close", None)
        if callable(close):
            close()


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_finance_2008_paragraph_insert_does_not_inherit_part_table_context() -> None:
    """Finance Act 2008 Sch. 36 para. 74 stays on the paragraph lane.

    The same source Part contains an earlier section-98 table amendment.  The
    current provision is an ordinary ``insert at the end`` into s. 100(2); its
    child payload must lower to paragraph ``g`` rather than a synthetic table
    row.
    """
    from farchive import Farchive

    effect_id = "key-86114edc83d3a09a1b4bc5843c73ca58"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            item
            for item in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if item.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        records: list[dict[str, object]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=records,
                allow_payload_identity_synthesis=False,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    assert str(ops[0].action) == "insert"
    assert ops[0].target.path == (
        ("section", "100"),
        ("subsection", "2"),
        ("paragraph", "g"),
    )
    assert ops[0].payload is not None
    assert str(ops[0].payload.kind) == "paragraph"
    assert ops[0].payload.label == "g"
    assert ops[0].payload.text == "Schedule 36 to the Finance Act 2008."
    assert not any("table_row_insert_selector:" in tag for tag in ops[0].provenance_tags)
    assert any(
        row.get("rule_id")
        == "uk_effect_table_source_parent_context_bounded_at_nearest_non_table_provision"
        and row.get("blocking") is False
        for row in records
    )


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_finance_2014_table_entries_use_typed_target_carrier() -> None:
    """2014/26 table entries retain table authority from ``s. 98 Table``.

    The child source clauses say only ``After the entry ...``; the table is
    named by the typed affected target rather than repeated in that child text.
    Lowering may therefore admit one descendant table, but replay must still
    reject an ambiguous physical shape.
    """
    from farchive import Farchive

    effect_ids = (
        "key-dce356dc8b3547c7fb7fee531c647dd6",
        "key-6b23f670a0177461ef875f84693fa1f2",
    )
    with Farchive(_DB_PATH, readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for effect_id in effect_ids:
            effect = next(item for item in effects if item.effect_id == effect_id)
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=[],
            )
            assert selection.extracted_el is not None
            assert selection.source_context.root is not None
            records: list[dict[str, object]] = []
            try:
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    lowering_rejections_out=records,
                    allow_payload_identity_synthesis=False,
                )
            finally:
                evict_source_root_caches(selection.source_context.root)

            assert len(ops) == 1
            selector_tag = next(
                tag
                for tag in ops[0].provenance_tags
                if tag.startswith(NOTE_TABLE_ROW_INSERT_SELECTOR)
            )
            selector = json.loads(
                selector_tag.removeprefix(NOTE_TABLE_ROW_INSERT_SELECTOR)
            )
            assert selector["source_names_table"] is False
            assert selector["selector_mode"] == "relating_entry"
            assert selector["source_selector_mode"] == "entry_group_heading"
            assert selector["entry_index"] == 1
            assert selector["allow_unique_descendant_table"] is True
            assert selector["table_carrier_source"] == "typed_effect_target"
            assert (
                selector["table_carrier_rule_id"]
                == UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID
            )
            assert (
                selector["table_carrier_entry_group_recovery_rule"]
                == "uk_effect_table_typed_target_entry_group_relating_row"
            )
            assert any(
                row.get("rule_id") == UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID
                and row.get("reason_code") == "typed_target_table_carrier_admitted"
                and row.get("blocking") is False
                for row in records
            )
            assert any(
                row.get("rule_id")
                == "uk_effect_table_typed_target_entry_group_relating_row"
                and row.get("reason_code")
                == "typed_target_entry_group_two_cell_row_admitted"
                and row.get("blocking") is False
                for row in records
            )

            # Drive the same compiled operation through the production replay
            # seam with one transparent subsection/table carrier.
            anchor = str(selector.get("source_relating_text") or selector.get("relating_text") or "")
            base_table = IRNode(
                kind=IRNodeKind.TABLE,
                children=(_table_row(anchor),),
            )
            base_section = IRNode(
                kind=IRNodeKind.SECTION,
                label="98",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="3",
                        children=(base_table,),
                    ),
                ),
            )
            statute = IRStatute(
                statute_id="ukpga/1970/9",
                title="Taxes Management Act 1970",
                body=IRNode(kind=IRNodeKind.BODY, children=(base_section,)),
            )
            adjudications: list[CompileAdjudication] = []
            executor = UKReplayExecutor(statute, adjudications_out=adjudications)
            executor.apply_op(ops[0])
            live_table = executor.statute.body.children[0].children[0].children[0]
            payload_rows = (
                list(ops[0].payload.children)
                if ops[0].payload is not None
                and str(ops[0].payload.kind) == "table"
                else [ops[0].payload]
            )
            assert len(live_table.children) == 1 + len(payload_rows)
            assert any(
                item.kind == "uk_effect_table_entry_row_insert"
                and item.blocking is False
                and item.detail.get("table_carrier") == "unique_descendant_table"
                for item in adjudications
            )


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_finance_1995_table_following_entries_use_source_parent_column_lane() -> None:
    """Finance Act 1995 s.57(3) owns a two-entry replacement in column two.

    The archive's affecting XML carries only a direct ``Text`` payload; the
    parent source provision supplies the table/column/action grammar.  This
    regression pins that typed seam to the real source and keeps the generic
    flat-fragment rejection available for nearby shapes.
    """
    from farchive import Farchive

    effect_id = "key-4e4818603b1e12c41987c784f54577a1"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            item
            for item in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if item.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        records: list[dict[str, object]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=records,
                allow_payload_identity_synthesis=False,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs["source_parent_rule_id"] == (
        "uk_effect_table_entry_row_replace_source_parent_following_entries"
    )
    assert ops[0].payload.attrs["source_column_index"] == "2"
    assert ops[0].payload.attrs["relating_texts"] == ("section 552",)
    assert not any(row.get("blocking") is True for row in records)
