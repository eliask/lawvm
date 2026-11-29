"""Untyped whole-Act effects repeal the Act only on the closed sentence form.

An effects-feed row aimed at the whole Act with no effect type lowers to a
whole-Act repeal only when the affecting instruction is exactly "The whole Act
is repealed." (with its own enumerator and closing full stop).  A saving
("except sections 3 and 4"), an extent qualifier ("in so far as it extends to
Scotland"), a relative clause ("which is repealed by Schedule 2") or any other
material stays a typed residual: repealing the whole Act on such text is an
over-repeal.
"""

from lxml import etree as ET

import pytest

from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_REJECT_RULE = "uk_effect_empty_type_whole_act_action_rejected"


def _compile_untyped_whole_act(text: str, pnumber: str = "1") -> tuple[list, list[dict]]:
    extracted_el = ET.fromstring(
        f"""
        <P1 xmlns="{_LEG_NS}" id="schedule-1-paragraph-{pnumber}">
          <Pnumber>{pnumber}</Pnumber>
          <Text>{text}</Text>
        </P1>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_untyped_whole_act_effect",
        effect_type="",
        applied=True,
        requires_applied=True,
        modified="2020-01-01",
        affected_uri="/id/ukpga/1999/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1999",
        affected_number="1",
        affected_provisions="Act",
        affecting_uri="/id/ukpga/2020/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions=f"Sch. 1 para. {pnumber}",
        affecting_title="Test Repeals Act 2020",
    )
    records: list[dict] = []
    ops = compile_effect_to_ir_ops(effect, extracted_el, sequence=0, lowering_rejections_out=records)
    return ops, records


@pytest.mark.parametrize(
    "text",
    [
        "The whole Act is repealed.",
        "The whole Act is repealed .",
        "(2) The whole Act is repealed.",
    ],
)
def test_closed_sentence_repeals_the_whole_act(text: str) -> None:
    ops, records = _compile_untyped_whole_act(text)
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].target.special is FacetKind.WHOLE_ACT
    assert _REJECT_RULE not in {record["rule_id"] for record in records}


_QUALIFIED_TEXTS = [
    "The whole Act, except sections 3 and 4, is repealed.",
    "The whole Act is repealed in so far as it extends to Scotland.",
    "Nothing in the whole Act which is repealed by Schedule 2 affects any order made under it.",
    "The whole Act is repealed, subject to the savings in Schedule 3.",
    "Subject to paragraph 4, the whole Act is repealed.",
    "The whole Act is repealed; but section 2 continues to have effect.",
]


@pytest.mark.parametrize("text", _QUALIFIED_TEXTS)
def test_qualified_whole_act_text_stays_residual(text: str) -> None:
    ops, records = _compile_untyped_whole_act(text)
    assert ops == []
    rejection = next(record for record in records if record["rule_id"] == _REJECT_RULE)
    assert rejection["blocking"] is True
    assert rejection["reason_code"] == "empty_effect_type_whole_act_action_unsafe"
    # The offending clause travels with the finding.
    assert text.split(",")[0] in rejection["extracted_text_preview"]


@pytest.mark.parametrize("text", _QUALIFIED_TEXTS[:3])
def test_strict_profile_rejects_qualified_whole_act_text(monkeypatch, text: str) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    ops, records = _compile_untyped_whole_act(text)
    assert ops == []
    assert any(
        record["rule_id"] == _REJECT_RULE and record["blocking"] is True for record in records
    )


def test_negated_whole_act_text_does_not_repeal() -> None:
    ops, records = _compile_untyped_whole_act("The whole Act shall not be repealed.")
    assert ops == []
    assert any(record["blocking"] is True for record in records)
