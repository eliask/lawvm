"""An effects-feed editorial comment does not place a UK insertion.

The comment column of the legislation.gov.uk effects feed is editorial
metadata ("s. 5A inserted (after s. 4)", "after section the", a note that
mentions a section and elsewhere a schedule paragraph).  An insertion anchor
comes from the affecting source text or from the previous insert of the same
effect; with neither, the lowered insert carries no preceding anchor.
"""

from lxml import etree as ET

import pytest

from lawvm.core.semantic_types import StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.witness_sidecars import _witness_for_op

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _compile_section_insert(lead_text: str, comments: str) -> list:
    extracted_el = ET.fromstring(
        f"""
        <P1 xmlns="{_LEG_NS}" id="section-2">
          <Pnumber>2</Pnumber>
          <P1para>
            <Text>{lead_text}</Text>
            <BlockAmendment>
              <P1group>
                <Title>New duty</Title>
                <P1 id="section-5A">
                  <Pnumber>5A</Pnumber>
                  <P1para><Text>A person must do the thing.</Text></P1para>
                </P1>
              </P1group>
            </BlockAmendment>
          </P1para>
        </P1>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_editorial_comment_anchor",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2020-01-01",
        affected_uri="/id/ukpga/1999/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1999",
        affected_number="1",
        affected_provisions="s. 5A",
        affecting_uri="/id/ukpga/2020/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 2",
        affecting_title="Test Act 2020",
        comments=comments,
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    return compile_effect_to_ir_ops(effect, extracted_el, sequence=0, lowering_rejections_out=[])


def _anchor(op) -> tuple[str | None, str | None]:
    witness = _witness_for_op(op)
    assert witness is not None
    anchor = witness.insertion_anchor_witness
    if anchor is None:
        return None, None
    return anchor.preceding_eid, anchor.anchor_source


@pytest.mark.parametrize(
    "comments",
    [
        "s. 5A inserted (after s. 4) by 2020 c. 1, s. 2",
        "inserted (after section the)",
        "after section 5; see Sch. 1 paragraph 3",
    ],
)
def test_editorial_comment_does_not_supply_an_insertion_anchor(comments: str) -> None:
    ops = _compile_section_insert("The following section is inserted in the 1999 Act—", comments)
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.INSERT
    preceding_eid, _ = _anchor(ops[0])
    assert preceding_eid is None


def test_source_named_anchor_still_places_the_insert() -> None:
    ops = _compile_section_insert(
        "After section 4 of the 1999 Act insert—",
        "inserted (after section 9)",
    )
    assert len(ops) == 1
    preceding_eid, anchor_source = _anchor(ops[0])
    assert preceding_eid == "section-4"
    assert anchor_source != "effect_comments_after_clause"
