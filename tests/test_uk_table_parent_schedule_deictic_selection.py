"""Source-parent table selectors choose the antecedent matching ``that Schedule``."""

from __future__ import annotations

from typing import Any

from lxml import etree as ET

from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord


_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _effect(*, effect_id: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="entry repealed",
        applied=True,
        requires_applied=True,
        modified="1996-04-29",
        affected_uri="/id/ukpga/1970/9/section/98",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 98 Table",
        affecting_uri="/id/ukpga/1996/8",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1996",
        affecting_number="8",
        affecting_provisions="Sch. 7 para. 29(b)",
        affecting_title="Finance Act 1996",
        in_force_dates=[{"date": "1996-04-29", "prospective": "false"}],
    )


def _source_root(*, with_schedule_antecedent: bool) -> ET._Element:
    antecedent = (
        ""
        if not with_schedule_antecedent
        else """
            <P3 id="schedule-7-paragraph-29-a">
              <Pnumber>a</Pnumber>
              <P3para><Text>a in the first column, the entry relating to
              paragraph 13(1) of Schedule 3 to the Taxes Act 1988, and</Text></P3para>
            </P3>
        """
    )
    return ET.fromstring(
        f"""
        <P1 xmlns="{_LEG_NS}" id="schedule-7-paragraph-29">
          <Pnumber>29</Pnumber>
          <P1para>
            <Text>In the Table in section 98 of the Taxes Management Act 1970—</Text>
            {antecedent}
            <P3 id="schedule-7-paragraph-29-b">
              <Pnumber>b</Pnumber>
              <P3para><Text>b in the second column, the entry relating to
              paragraph 6C of that Schedule,</Text></P3para>
            </P3>
            <Text>shall be omitted.</Text>
          </P1para>
        </P1>
        """
    )


def _compile(root: ET._Element) -> tuple[list[Any], list[dict[str, Any]]]:
    extracted_el = root.find(f".//{{{_LEG_NS}}}P3[@id='schedule-7-paragraph-29-b']")
    assert extracted_el is not None
    diagnostics: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(effect_id="uk-test-parent-schedule-deictic"),
        extracted_el,
        source_root=root,
        lowering_rejections_out=diagnostics,
    )
    return ops, diagnostics


def test_schedule_deictic_uses_schedule_witness_even_when_act_witness_also_exists() -> None:
    ops, diagnostics = _compile(_source_root(with_schedule_antecedent=True))

    assert len(ops) == 1
    op = ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.kind is TextPatchKindEnum.DELETE
    assert op.text_patch.selector.match_text == (
        "paragraph 6C of Schedule 3 to the Taxes Act 1988"
    )
    selector = next(
        tag.removeprefix("table_cell_selector:")
        for tag in op.provenance_tags
        if tag.startswith("table_cell_selector:")
    )
    assert '"source_deictic_antecedent_kind": "schedule"' in selector
    assert '"source_deictic_reference": "Schedule 3 to the Taxes Act 1988"' in selector
    assert any(
        row.get("rule_id") == "uk_effect_source_parent_table_column_entry_omission_text_patch"
        and row.get("blocking") is False
        and row.get("source_deictic_antecedent_kind") == "schedule"
        for row in diagnostics
    )


def test_schedule_deictic_without_schedule_witness_remains_blocked() -> None:
    ops, diagnostics = _compile(_source_root(with_schedule_antecedent=False))

    assert ops == []
    assert any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        and row.get("blocking") is True
        for row in diagnostics
    )
    assert not any(
        row.get("rule_id") == "uk_effect_source_parent_table_column_entry_omission_text_patch"
        and row.get("blocking") is False
        for row in diagnostics
    )
