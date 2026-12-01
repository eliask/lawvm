"""A bare single-quoted omission operand is not a schedule-entry anchor.

The schedule-list repeal selector falls back to the quoted span directly after
"omit". Without origin evidence that span became the repeal anchor, so
``omit 'alpha'.`` repealed the schedule entry whose text starts with "alpha".
The selector now marks that origin, and lowering blocks it under the existing
quoted-word-omission residual. Double-quoted operands were already blocked by
the omission parser, and an explicitly named entry still repeals.
"""

import json
from typing import Any

import pytest
from lxml import etree as ET

from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_RULE_ID = "uk_effect_schedule_list_entry_quoted_word_omission_rejected"
_REPEAL_RULE_ID = "uk_effect_schedule_list_entry_repeal"
_SELECTOR_TAG = "schedule_list_entry_repeal_selector:"


def _compile(text: str, provisions: str) -> tuple[list[Any], list[dict[str, Any]]]:
    number = provisions.removeprefix("Sch. ")
    root = ET.fromstring(
        f'<Legislation xmlns="{_LEG_NS}"><P1 id="effect"><Pnumber>1</Pnumber>'
        f"<P1para><Text>{text}</Text></P1para></P1></Legislation>"
    )
    extracted = next(el for el in root.iter() if el.get("id") == "effect")
    effect = UKEffectRecord(
        effect_id="uk_test_quoted_operand_repeal",
        effect_type="words omitted",
        applied=True,
        requires_applied=True,
        modified="2010-07-01",
        affected_uri=f"/id/ukpga/2007/3/schedule/{number}",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2007",
        affected_number="3",
        affected_provisions=provisions,
        affecting_uri="/id/ukpga/2010/1/schedule/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2010",
        affecting_number="1",
        affecting_provisions="Sch. 1 para. 1",
        affecting_title="Test Act",
        in_force_dates=[],
    )
    records: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(effect, extracted, source_root=root, lowering_rejections_out=records)
    return ops, records


def _blocking(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record.get("blocking") is True]


def _assert_quoted_word_omission_blocked(ops: list[Any], records: list[dict[str, Any]], operand: str) -> dict[str, Any]:
    assert ops == []
    blocking = _blocking(records)
    assert [record["rule_id"] for record in blocking] == [_RULE_ID]
    record = blocking[0]
    assert record["reason_code"] == "quoted_word_omission_is_not_schedule_entry_repeal"
    assert record["operands"] == [operand]
    assert record["strict_disposition"] == "block"
    return record


@pytest.mark.parametrize(("text", "operand"), [("omit 'alpha'.", "alpha"), ("omit '1'.", "1")])
def test_bare_single_quoted_operand_is_blocked_not_repealed(text: str, operand: str) -> None:
    ops, records = _compile(text, "Sch. 1")

    record = _assert_quoted_word_omission_blocked(ops, records, operand)
    assert record["source_anchor_form"] == "quoted_omission_operand"


@pytest.mark.parametrize(("text", "operand"), [('omit "alpha".', "alpha"), ('omit "1".', "1")])
def test_double_quoted_operand_stays_blocked(text: str, operand: str) -> None:
    ops, records = _compile(text, "Sch. 1")

    _assert_quoted_word_omission_blocked(ops, records, operand)


def test_explicitly_named_entry_still_repeals_only_that_entry() -> None:
    ops, records = _compile("a omit the entry for “NHS Health Scotland”, and", "Sch. 3")

    assert [(op.action.value, str(op.target), op.witness_rule_id) for op in ops] == [
        ("repeal", "@supplements schedule:3", _REPEAL_RULE_ID)
    ]
    selectors = [
        json.loads(tag.split(":", 1)[1]) for op in ops for tag in op.provenance_tags if tag.startswith(_SELECTOR_TAG)
    ]
    assert [selector.get("anchors") for selector in selectors] == [["NHS Health Scotland"]]
    assert [selector.get("source_anchor_form") for selector in selectors] == [None]
    assert _blocking(records) == []
