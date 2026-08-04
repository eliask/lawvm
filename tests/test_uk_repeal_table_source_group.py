from __future__ import annotations

import json
from pathlib import Path

from lxml import etree as ET

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.table_sources import (
    _uk_table_driven_repeal_table_quoted_words_text_repeal,
)
from lawvm.uk_legislation.xml_helpers import _text_content
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline


_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _effect(
    *,
    affecting_provisions: str,
    comments: str = "",
    affected_provisions: str = "s. 42(5)",
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_repeal_table_source_group",
        effect_type="words repealed",
        applied=True,
        requires_applied=False,
        modified="",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions=affected_provisions,
        affecting_uri="/id/ukpga/1997/58",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1997",
        affecting_number="58",
        affecting_provisions=affecting_provisions,
        affecting_title="Test Finance Act",
        in_force_dates=[{"date": "1997-07-31", "prospective": "false"}],
        comments=comments,
    )


def _source_xml() -> ET._Element:
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-8">
            <Part id="schedule-8-part-II">
              <Chapter id="schedule-8-part-II-chapter-9">
                <Number>(9)</Number><Title>First group</Title>
                <Tabular><TableText><Para><Text>(9) First group</Text></Para></TableText>
                  <table xmlns="http://www.w3.org/1999/xhtml"><tbody>
                    <tr><th>Chapter</th><th>Short title</th><th>Extent of repeal</th></tr>
                    <tr><td>1970 c. 9.</td><td>The Taxes Management Act 1970.</td>
                      <td>In section 42, in subsection (5), the words from “and the reference in subsection (4) above” onwards.</td></tr>
                    <tr><td></td><td></td>
                      <td>In section 42, in subsection (5), the words “Subject to subsection (5A) below,”.</td></tr>
                  </tbody></table>
                </Tabular>
              </Chapter>
              <Chapter id="schedule-8-part-II-chapter-10">
                <Number>(10)</Number><Title>Second group</Title>
                <Tabular><TableText><Para><Text>(10) Second group</Text></Para></TableText>
                  <table xmlns="http://www.w3.org/1999/xhtml"><tbody>
                    <tr><th>Chapter</th><th>Short title</th><th>Extent of repeal</th></tr>
                    <tr><td>1970 c. 9.</td><td>The Taxes Management Act 1970.</td>
                      <td>In section 42, the words “wrong group” onwards.</td></tr>
                  </tbody></table>
                </Tabular>
              </Chapter>
            </Part>
          </Schedule>
        </Legislation>
        """
    )


def test_source_group_scope_and_comment_witness_select_one_repeal_row() -> None:
    source = _source_xml()
    result = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=_effect(
            affecting_provisions="Sch. 8 Pt. 2(9)",
            comments='words “and the reference in subsection (4) above” onwards',
        ),
        extracted_el=source,
        extracted_text=_text_content(source),
        source_root=source,
        target=LegalAddress(
            path=(("section", "42"), ("subsection", "5"), ("paragraph", "a"))
        ),
    )

    assert result.original == "and the reference in subsection (4) above"
    assert result.match_count == 1
    assert result.source_group_scope is not None
    assert result.source_group_scope.group_ref == "9"
    assert result.source_comment_witness is not None
    assert result.source_comment_witness.quoted_text == (
        "and the reference in subsection (4) above"
    )
    assert result.source_target_recovery is not None
    assert str(result.replay_target) == "section:42/subsection:5"


def test_source_group_without_comment_preserves_same_group_ambiguity() -> None:
    source = _source_xml()
    result = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=_effect(affecting_provisions="Sch. 8 Pt. 2(9)"),
        extracted_el=source,
        extracted_text=_text_content(source),
        source_root=source,
        target=LegalAddress(
            path=(("section", "42"), ("subsection", "5"), ("paragraph", "a"))
        ),
    )

    assert result.original is None
    assert result.reason_code == "no_unique_matching_repeal_table_row"
    assert result.match_count == 2
    assert result.source_group_scope is not None


def test_named_table_column_entry_form_is_lowered_with_exact_cell_selector() -> None:
    source = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-26"><Part id="schedule-26-part-V">
            <Tabular><TableText><Para><Text>(10) Entries</Text></Para></TableText>
              <table xmlns="http://www.w3.org/1999/xhtml"><tbody>
                <tr><th>Chapter</th><th>Short title</th><th>Extent of repeal</th></tr>
                <tr><td>1970 c. 9.</td><td>The Taxes Management Act 1970.</td>
                  <td>In the Table in section 98, in the second column the entry relating to paragraphs 11 to 14 of Schedule 5 to the Taxation of Chargeable Gains Act 1992.</td></tr>
              </tbody></table>
            </Tabular>
          </Part></Schedule>
        </Legislation>
        """
    )
    result = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=_effect(
            affecting_provisions="Sch. 26 Pt. 5(10)",
            affected_provisions="s. 98 Table",
        ),
        extracted_el=source,
        extracted_text=_text_content(source),
        source_root=source,
        target=LegalAddress(path=(("section", "98"), ("subsection", "table"))),
    )

    assert result.rule_id == "uk_effect_repeal_table_column_entry_text_repeal"
    assert result.original == (
        "paragraphs 11 to 14 of Schedule 5 to the Taxation of Chargeable Gains Act 1992"
    )
    assert result.table_cell_selector is not None
    assert result.source_group_scope is not None


def test_named_table_column_entry_replays_from_pseudo_table_target() -> None:
    source = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-26"><Part id="schedule-26-part-V">
            <Tabular><TableText><Para><Text>(10) Entries</Text></Para></TableText>
              <table xmlns="http://www.w3.org/1999/xhtml"><tbody>
                <tr><th>Chapter</th><th>Extent of repeal</th></tr>
                <tr><td>1970 c. 9.</td><td>
                  In the Table in section 98, in the second column the entry relating to
                  paragraphs 11 to 14 of Schedule 5 to the Taxation of Chargeable Gains Act 1992.
                </td></tr>
              </tbody></table>
            </Tabular>
          </Part></Schedule>
        </Legislation>
        """
    )
    effect = _effect(
        affecting_provisions="Sch. 26 Pt. 5(10)",
        affected_provisions="s. 98 Table",
    )
    lowering_records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        source,
        sequence=0,
        source_root=source,
        lowering_rejections_out=lowering_records,
    )
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.TEXT_PATCH
    assert ops[0].target.path == (("section", "98"), ("subsection", "table"))
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith("table_cell_selector:")
    )
    selector = json.loads(selector_tag.removeprefix("table_cell_selector:"))
    assert selector["allow_unique_descendant_table"] is True
    assert selector["table_marker_parent_target"] == "section:98"

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="1970 c. 9."),
                    IRNode(
                        kind=IRNodeKind.CELL,
                        text=(
                            "paragraphs 11 to 14 of Schedule 5 to the "
                            "Taxation of Chargeable Gains Act 1992"
                        ),
                    ),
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
    assert replayed_table.children[0].children[1].text == ""
    assert not any(row.kind == "uk_replay_table_shape_gap" for row in adjudications)


def test_multiple_quoted_table_words_are_not_silently_truncated() -> None:
    source = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-27"><Part id="schedule-27-part-III">
            <Chapter id="schedule-27-part-III-chapter-2"><Number>(2)</Number>
              <Tabular><table xmlns="http://www.w3.org/1999/xhtml"><tbody>
                <tr><th>Chapter</th><th>Short title</th><th>Extent of repeal</th></tr>
                <tr><td>1970 c. 9.</td><td>The Taxes Management Act 1970.</td>
                  <td>In section 98, in the second column of the Table, the words “Schedule 13;” and “Schedule 13A, paragraphs 11, 12 and 13;”.</td></tr>
              </tbody></table></Tabular>
            </Chapter>
          </Part></Schedule>
        </Legislation>
        """
    )
    result = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=_effect(
            affecting_provisions="Sch. 27 Pt. 3(2)",
            affected_provisions="s. 98 Table",
        ),
        extracted_el=source,
        extracted_text=_text_content(source),
        source_root=source,
        target=LegalAddress(path=(("section", "98"), ("subsection", "table"))),
    )

    assert result.rule_id == "uk_effect_repeal_table_multiple_quoted_words_selector"
    assert result.original == "Schedule 13;"
    assert result.additional_originals == (
        "Schedule 13A, paragraphs 11, 12 and 13;",
    )
    assert result.source_group_scope is not None
    assert result.table_cell_selector is not None
    assert result.table_cell_selector["selector_mode"] == "unique_column_text"
    assert result.table_cell_selector["column_index"] == 2
    assert result.table_cell_selector["match_scope"] == "contains"


def test_multiple_quoted_table_words_replay_through_nested_column_carrier() -> None:
    source = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-27"><Part id="schedule-27-part-III">
            <Chapter id="schedule-27-part-III-chapter-2"><Number>(2)</Number>
              <Tabular><table xmlns="http://www.w3.org/1999/xhtml"><tbody>
                <tr><th>Chapter</th><th>Short title</th><th>Extent of repeal</th></tr>
                <tr><td>1970 c. 9.</td><td>The Taxes Management Act 1970.</td>
                  <td>In section 98, in the second column of the Table, the words “Schedule 13;” and “Schedule 13A, paragraphs 11, 12 and 13;”.</td></tr>
              </tbody></table></Tabular>
            </Chapter>
          </Part></Schedule>
        </Legislation>
        """
    )
    effect = _effect(
        affecting_provisions="Sch. 27 Pt. 3(2)",
        affected_provisions="s. 98 Table",
    )
    diagnostics: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        source,
        sequence=0,
        source_root=source,
        lowering_rejections_out=diagnostics,
    )
    assert len(ops) == 2
    selectors = [
        json.loads(
            next(tag for tag in op.provenance_tags if tag.startswith("table_cell_selector:"))
            .removeprefix("table_cell_selector:")
        )
        for op in ops
    ]
    assert [selector["match_text"] for selector in selectors] == [
        "Schedule 13;",
        "Schedule 13A, paragraphs 11, 12 and 13;",
    ]
    assert all(selector["allow_unique_descendant_table"] is True for selector in selectors)

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="1970 c. 9."),
                    IRNode(
                        kind=IRNodeKind.CELL,
                        text="Schedule 13; Schedule 13A, paragraphs 11, 12 and 13;",
                    ),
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
    assert replayed_table.children[0].children[1].text.strip() == ""
    assert not any(row.kind == "uk_replay_table_shape_gap" for row in adjudications)


def test_column_words_selector_requires_one_explicit_column() -> None:
    source = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <Schedule id="schedule-1"><Part id="schedule-1-part-I">
            <Tabular><table xmlns="http://www.w3.org/1999/xhtml"><tbody>
              <tr><th>Reference</th><th>Extent of repeal</th></tr>
              <tr><td>1970 c. 9.</td><td>In section 98, in the Table, the words “Schedule 13;”.</td></tr>
            </tbody></table></Tabular>
          </Part></Schedule>
        </Legislation>
        """
    )
    result = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=_effect(
            affecting_provisions="Sch. 1 Pt. 1",
            affected_provisions="s. 98 Table",
        ),
        extracted_el=source,
        extracted_text=_text_content(source),
        source_root=source,
        target=LegalAddress(path=(("section", "98"), ("subsection", "table"))),
    )
    assert result.original == "Schedule 13;"
    assert result.table_cell_selector is None
