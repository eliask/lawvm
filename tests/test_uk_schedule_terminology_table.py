"""Source-owned lowering for UK terminology substitution tables."""

from __future__ import annotations

from lxml import etree as ET

from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord


_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_RULE_ID = "uk_effect_schedule_terminology_table_word_substitution"
_UNRESOLVED_RULE_ID = f"{_RULE_ID}_unresolved"


def _source_root(*, duplicate: bool = False, wrong_target: bool = False) -> ET._Element:
    target = "Section 20B" if wrong_target else "Section 20A"
    body_target = "Section 20B" if wrong_target else "Section 20A"
    duplicate_table = """
      <table><tbody>
        <tr><th>Provision of the Interpretation Act 1978 (c. 30)</th>
            <th>Existing expression</th><th>Substituted expression</th></tr>
        <tr><td>Section 20A</td><td>“Community instrument”</td>
            <td>“ EU instrument ”</td></tr>
      </tbody></table>
    """ if duplicate else ""
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="effect"><Pnumber>1</Pnumber><P1para>
            <Text>For the words in the corresponding entry substitute—</Text>
          </P1para></P1>
          <Schedule><Part><Tabular><table>
            <tbody>
              <tr><th>Provision of the Interpretation Act 1978 (c. 30)</th>
                  <th>Existing expression</th><th>Substituted expression</th></tr>
              <tr><td>{target} (heading) (references to Community instruments)</td>
                  <td>“Community instruments”</td><td>“ EU instruments ”</td></tr>
              <tr><td>{body_target}</td><td>“Community instrument”</td>
                  <td>“ EU instrument ”</td></tr>
              <tr><td>Schedule 1 (definitions)</td>
                  <td>“ “The Communities”, “the Treaties” or “the Community Treaties””</td>
                  <td>“ “ The EU ” or “ the EU Treaties ” ”
                    (to be substituted in the appropriate place in the Schedule)</td></tr>
            </tbody>
          </table>{duplicate_table}</Tabular></Part></Schedule>
        </Legislation>
        """
    )


def _effect(*, affected_provisions: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=f"test-{affected_provisions}",
        effect_type="words substituted",
        applied=True,
        requires_applied=True,
        modified="2009-12-01",
        affected_uri="/id/ukpga/1978/30",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1978",
        affected_number="30",
        affected_provisions=affected_provisions,
        affecting_uri="/id/ukpga/2008/7",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2008",
        affecting_number="7",
        affecting_provisions="Sch. Pt. 2",
        affecting_title="European Union (Amendment) Act 2008",
        in_force_dates=[{"date": "2009-12-01", "prospective": "false"}],
    )


def _compile(
    root: ET._Element,
    effect: UKEffectRecord,
) -> tuple[list[object], list[dict[str, object]]]:
    extracted = next(element for element in root.iter() if element.get("id") == "effect")
    records: list[dict[str, object]] = []
    operations = compile_effect_to_ir_ops(
        effect,
        extracted,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )
    return operations, records


def test_schedule_terminology_rows_lower_heading_body_and_schedule() -> None:
    cases = (
        (
            "s. 20A heading",
            "Community instruments",
            "EU instruments",
            FacetKind.HEADING,
        ),
        (
            "s. 20A",
            "Community instrument",
            "EU instrument",
            None,
        ),
        (
            "Sch. 1",
            '“ The Communities ”, “ the Treaties ” or “ the Community Treaties ”',
            '“ The EU ” or “ the EU Treaties ”',
            None,
        ),
    )
    for affected_provisions, original, replacement, facet in cases:
        operations, records = _compile(_source_root(), _effect(affected_provisions=affected_provisions))
        assert len(operations) == 1
        operation = operations[0]
        assert operation.action is StructuralAction.TEXT_PATCH
        assert operation.target.special is facet
        assert operation.text_patch is not None
        assert operation.text_patch.selector.match_text == original
        assert operation.text_patch.replacement == replacement
        assert any(
            row.get("rule_id") == _RULE_ID and row.get("blocking") is False
            and row.get("reason_code") == "unique_schedule_terminology_table_row_match"
            for row in records
        )


def test_schedule_terminology_duplicate_rows_remain_blocking() -> None:
    operations, records = _compile(
        _source_root(duplicate=True),
        _effect(affected_provisions="s. 20A"),
    )
    assert not operations
    assert any(
        row.get("rule_id") == _UNRESOLVED_RULE_ID and row.get("blocking") is True
        for row in records
    )


def test_schedule_terminology_row_target_mismatch_does_not_widen() -> None:
    operations, records = _compile(
        _source_root(wrong_target=True),
        _effect(affected_provisions="s. 20A"),
    )
    assert not operations
    assert not any(row.get("rule_id") == _RULE_ID for row in records)
    assert any(bool(row.get("blocking")) for row in records)
