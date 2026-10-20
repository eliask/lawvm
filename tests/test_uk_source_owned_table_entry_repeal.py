"""Source-owned repeal-table entry instructions stay typed and bounded."""

import json
from dataclasses import replace
from pathlib import Path

from lxml import etree as ET

from farchive import Farchive
from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import (
    UKEffectRecord,
    load_effects_for_statute_from_archive,
)
from lawvm.uk_legislation.provenance_notes import NOTE_TABLE_CELL_SELECTOR
from lawvm.uk_legislation.table_sources import (
    _uk_table_driven_repeal_table_quoted_words_text_repeal,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.source_adjudication import classify_uk_manual_compile_frontier
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.tools.uk_effect import uk_effect_report_jsonable

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]


def _effect(*, affecting_provisions: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk-source-owned-table-entry-test",
        effect_type="entry repealed",
        applied=True,
        requires_applied=True,
        modified="2009-04-01",
        affected_uri="/id/ukpga/1970/9/section/98",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 98 Table",
        affecting_uri="/id/ukpga/2007/3",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2007",
        affecting_number="3",
        affecting_provisions=affecting_provisions,
        affecting_title="Income Tax Act 2007",
        in_force_dates=[{"date": "2009-04-01", "prospective": "false"}],
    )


def _source_root(
    *,
    child_label: str = "a",
    entry_text: str = "regulations under section 42A of ICTA",
) -> ET._Element:
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-1">
            <P1 id="schedule-1-paragraph-260">
              <Pnumber>260</Pnumber>
              <P1para>
                <P2 id="schedule-1-paragraph-260-8">
                  <Pnumber>8</Pnumber>
                  <P2para>
                    <Text>In the first column of the Table in section 98—</Text>
                    <P3 id="schedule-1-paragraph-260-8-{child_label}">
                      <Pnumber>{child_label}</Pnumber>
                      <P3para><Text>{child_label} omit the entry relating to {entry_text},</Text></P3para>
                    </P3>
                  </P2para>
                </P2>
              </P1para>
            </P1>
          </Schedule>
          <Schedule id="schedule-3">
            <Part id="schedule-3-part-1">
              <Tabular>
                <table xmlns="http://www.w3.org/1999/xhtml">
                  <thead><tr><th>Reference</th><th>Extent of repeal or revocation</th></tr></thead>
                  <tbody><tr>
                    <td>Taxes Management Act 1970 (c. 9)</td>
                    <td>In the first column of the Table in section 98— the entry relating to {entry_text}.</td>
                  </tr></tbody>
                </table>
              </Tabular>
            </Part>
          </Schedule>
        </Legislation>
        """
    )


def test_source_owned_entry_instruction_lowers_to_exact_cell_delete() -> None:
    root = _source_root()
    extracted_el = root.find(f".//{{{_LEG_NS}}}Part")
    assert extracted_el is not None
    diagnostics: list[dict[str, object]] = []

    ops = compile_effect_to_ir_ops(
        _effect(affecting_provisions="Sch. 1 para. 260(8)(a) Sch. 3 Pt. 1"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=diagnostics,
    )

    assert len(ops) == 1
    assert ops[0].action is StructuralAction.TEXT_PATCH
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.kind is TextPatchKindEnum.DELETE
    assert ops[0].text_patch.selector.match_text == (
        "regulations under section 42A of ICTA"
    )
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["source_table_mode"] == "source_owned_entry_instruction"
    assert selector["source_entry_instruction_element_id"] == (
        "schedule-1-paragraph-260-8-a"
    )
    assert selector["column_index"] == 1
    assert selector["allow_unique_descendant_table"] is True
    assert selector["table_marker_parent_target"] == "section:98"
    assert not any(
        row.get("rule_id") == "uk_effect_repeal_table_quoted_words_text_repeal_unresolved"
        for row in diagnostics
    )


def test_source_owned_table_marker_replays_against_nested_table() -> None:
    root = _source_root(entry_text="regulations under section 42A of ICTA")
    extracted_el = root.find(f".//{{{_LEG_NS}}}Part")
    assert extracted_el is not None
    ops = compile_effect_to_ir_ops(
        _effect(affecting_provisions="Sch. 1 para. 260(8)(a) Sch. 3 Pt. 1"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=[],
    )
    assert len(ops) == 1
    assert str(ops[0].target) == "section:98/subsection:table"

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="regulations under section 42A of ICTA"),
                    IRNode(kind=IRNodeKind.CELL, text="surviving consequence"),
                ),
            ),
        ),
    )
    base = IRStatute(
        statute_id="ukpga/1970/9",
        title="Income Tax Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="98",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            children=(table,),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base,
        ops,
        adjudications_out=adjudications,
    )
    replayed_table = replayed.body.children[0].children[0].children[0]
    assert replayed_table.children[0].children[0].text == ""
    assert replayed_table.children[0].children[1].text == "surviving consequence"
    assert not any(row.kind == "uk_replay_table_shape_gap" for row in adjudications)


def test_source_entry_claim_is_not_invented_for_a_savings_note() -> None:
    source = ET.fromstring(
        """
        <Legislation>
          <Schedule id="schedule-18"><Part id="schedule-18-part-VI">
            <Tabular><table xmlns="http://www.w3.org/1999/xhtml"><tbody>
              <tr><th>Reference</th><th>Extent of repeal</th></tr>
              <tr><td>1970 c. 9.</td><td>In section 98, in the first column of the Table— the entry relating to section 737(8) of the Taxes Act 1988; and in the second column, the entry relating to section 180(1) of that Act.</td></tr>
            </tbody></table></Tabular>
          </Part></Schedule>
        </Legislation>
        """
    )
    result = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=UKEffectRecord(
            effect_id="uk-savings-note-table-entry",
            effect_type="words repealed",
            applied=True,
            requires_applied=True,
            modified="1997-07-31",
            affected_uri="/id/ukpga/1970/9",
            affected_class="UnitedKingdomPublicGeneralAct",
            affected_year="1970",
            affected_number="9",
            affected_provisions="s. 98 Table",
            affecting_uri="/id/ukpga/1997/16",
            affecting_class="UnitedKingdomPublicGeneralAct",
            affecting_year="1997",
            affecting_number="16",
            affecting_provisions="Sch. 18 Pt. 6(3) Note 2",
            affecting_title="Finance Act 1997",
            in_force_dates=[{"date": "1997-07-31", "prospective": "false"}],
        ),
        extracted_el=source,
        extracted_text=" ".join(str(part) for part in source.itertext()),
        source_root=source,
        target=LegalAddress(path=(("section", "98"), ("subsection", "table"))),
    )

    assert result.recognized is True
    assert result.original is None
    assert result.reason_code == "no_unique_matching_repeal_table_row"


def test_archive_savings_note_table_row_stays_conserved_manual_frontier() -> None:
    """The production feed note must not borrow its parent repeal-table row."""
    effect_id = "key-e735896d09388e44fac75ee92a98deb5"
    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if effect.effect_id == effect_id
        )
        diagnostics: list[dict[str, object]] = []
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=diagnostics,
        )
        root = selection.source_context.root
        try:
            assert selection.extracted_el is not None
            lowering: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=root,
                lowering_rejections_out=lowering,
            )
            assert ops == []
            unresolved = next(
                row
                for row in lowering
                if row.get("rule_id")
                == "uk_effect_repeal_table_quoted_words_text_repeal_unresolved"
            )
            frontier = classify_uk_manual_compile_frontier(
                effect_type=effect.effect_type or "",
                affecting_provisions=effect.affecting_provisions or "",
                source_pathology="unhandled_instruction_text",
                extracted_tag="Schedule",
                extracted_text=" ".join(
                    str(part) for part in selection.extracted_el.itertext()
                ),
                lowering_rejections=(unresolved,),
                compiled_op_count=0,
                replay_applicable=True,
                structural_for_replay=True,
            )
            assert (
                frontier["rule_id"]
                == "uk_manual_frontier_savings_references_qualified_repeal_candidate"
            )
            report = uk_effect_report_jsonable(
                statute_id="ukpga/1970/9",
                effect=effect,
                source_pathology="unhandled_instruction_text",
                extracted=selection.extracted_el,
                lowering_rejections=[dict(unresolved)],
                compare_shape="",
                candidate=False,
                op_rows=[],
            )
            assert report["summary"]["manual_compile_rule_id"] == (
                "uk_manual_frontier_savings_references_qualified_repeal_candidate"
            )
            assert report["summary"]["assessment_verdict"] != "satisfied"
        finally:
            if root is not None:
                evict_source_root_caches(root)


def test_source_entry_roman_child_label_preserves_xml_identity() -> None:
    root = _source_root(
        child_label="i",
        entry_text="paragraph 5(2) of Schedule 15B to ICTA",
    )
    extracted_el = root.find(f".//{{{_LEG_NS}}}Part")
    assert extracted_el is not None
    diagnostics: list[dict[str, object]] = []

    ops = compile_effect_to_ir_ops(
        _effect(affecting_provisions="Sch. 1 para. 260(8)(i) Sch. 3 Pt. 1"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=diagnostics,
    )

    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["source_entry_instruction_element_id"] == (
        "schedule-1-paragraph-260-8-i"
    )


def test_source_parent_omit_entries_list_lowers_without_repealing_table_host() -> None:
    source = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-23">
            <P1 id="schedule-23-paragraph-51">
              <P1para>
                <P2 id="schedule-23-paragraph-51-3">
                  <P2para>
                    <Text>In the Table in section 98 (special returns etc), omit the entries (so far as they continue to have effect) relating to—</Text>
                    <P3 id="schedule-23-paragraph-51-3-a">
                      <Pnumber>a</Pnumber>
                      <P3para><Text>section 77I of TMA 1970, and</Text></P3para>
                    </P3>
                  </P2para>
                </P2>
              </P1para>
            </P1>
          </Schedule>
        </Legislation>
        """
    )
    extracted_el = source.find(f".//{{{_LEG_NS}}}P2")
    assert extracted_el is not None
    diagnostics: list[dict[str, object]] = []

    ops = compile_effect_to_ir_ops(
        _effect(affecting_provisions="Sch. 23 para. 51(3)(a)"),
        extracted_el,
        sequence=0,
        source_root=source,
        lowering_rejections_out=diagnostics,
    )

    assert len(ops) == 1
    assert ops[0].action is StructuralAction.TEXT_PATCH
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.kind is TextPatchKindEnum.DELETE
    assert ops[0].text_patch.selector.match_text == "section 77I of TMA 1970"
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["selector_mode"] == "unique_relating_text"
    assert selector["source_table_mode"] == "source_owned_list_entry_instruction"
    assert selector["source_entry_instruction_element_id"] == (
        "schedule-23-paragraph-51-3-a"
    )
    assert not any(row.get("blocking") for row in diagnostics)


def test_source_parent_omit_entries_list_replays_against_descendant_table() -> None:
    source = _source_root(child_label="a", entry_text="section 77I of TMA 1970")
    # Replace the single-entry shape with the parent-owned list shape used by
    # Finance Act 2011: the addressed child carries only the entry text while
    # the P2 parent owns the table/section omission instruction.
    repeal_schedule = source.find(f".//{{{_LEG_NS}}}Schedule[@id='schedule-3']")
    assert repeal_schedule is not None
    source.remove(repeal_schedule)
    parent = source.find(f".//{{{_LEG_NS}}}P2")
    assert parent is not None
    parent_text = parent.find(f".//{{{_LEG_NS}}}Text")
    assert parent_text is not None
    parent_text.text = (
        "In the Table in section 98 (special returns etc), omit the entries "
        "(so far as they continue to have effect) relating to—"
    )
    child_text = parent.find(f".//{{{_LEG_NS}}}P3para/{{{_LEG_NS}}}Text")
    assert child_text is not None
    child_text.text = "section 77I of TMA 1970, and"
    extracted_el = parent
    diagnostics: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        replace(
            _effect(affecting_provisions="Sch. 1 para. 260(8)(a)"),
            effect_type="entry omitted",
        ),
        extracted_el,
        sequence=0,
        source_root=source,
        lowering_rejections_out=diagnostics,
    )
    assert len(ops) == 1

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="section 77I of TMA 1970"),
                    IRNode(kind=IRNodeKind.CELL, text="surviving consequence"),
                ),
            ),
        ),
    )
    base = IRStatute(
        statute_id="ukpga/1970/9",
        title="Income Tax Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="98",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            children=(table,),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base,
        ops,
        adjudications_out=adjudications,
    )
    replayed_table = replayed.body.children[0].children[0].children[0]
    assert replayed_table.children[0].children[0].text == ""
    assert replayed_table.children[0].children[1].text == "surviving consequence"
    assert not any(
        row.kind == "uk_replay_target_not_found" for row in adjudications
    )
