"""Source-owned lowering for UK terminology substitution tables."""

from __future__ import annotations

from lxml import etree as ET

from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.canonicalize import (
    UKCanonicalNodeMatch,
    uk_schedule_partition_schedule_entry_matches,
)
from lawvm.uk_legislation.target_anchors import uk_match_kind_label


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
) -> tuple[list[LegalOperation], list[dict[str, object]]]:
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
        if affected_provisions == "Sch. 1":
            assert operation.target.path == (
                ("schedule", "1"),
                ("schedule_entry", "The Communities"),
            )
        else:
            assert operation.target.path == (("section", "20a"),)
        assert operation.text_patch is not None
        assert operation.text_patch.selector.match_text == original
        assert operation.text_patch.replacement == replacement
        assert any(
            row.get("rule_id") == _RULE_ID and row.get("blocking") is False
            and row.get("reason_code") == "unique_schedule_terminology_table_row_match"
            for row in records
        )
        if affected_provisions == "Sch. 1":
            assert any(
                row.get("rule_id")
                == "uk_effect_schedule_terminology_definition_entry_target_refined"
                and row.get("blocking") is False
                and row.get("definition_term") == "The Communities"
                for row in records
            )
        else:
            assert not any(
                row.get("rule_id")
                == "uk_effect_schedule_terminology_definition_entry_target_refined"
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


def test_schedule_entry_matching_uses_typed_definition_term_only() -> None:
    node = IRNode(
        kind=IRNodeKind.SCHEDULE_ENTRY,
        label="1",
        text="The Communities — legacy text",
        attrs={"definition_term": "The Communities"},
    )
    assert uk_match_kind_label(node, "schedule_entry", "The Communities")
    assert uk_match_kind_label(node, "schedule_entry", " the   communities ")
    assert not uk_match_kind_label(node, "schedule_entry", "The Treaties")

    unmarked = IRNode(
        kind=IRNodeKind.SCHEDULE_ENTRY,
        label="1",
        text="The Communities",
    )
    assert not uk_match_kind_label(unmarked, "schedule_entry", "The Communities")


def test_schedule_entry_target_descends_only_through_partition_wrappers() -> None:
    entry = IRNode(
        kind=IRNodeKind.SCHEDULE_ENTRY,
        attrs={"definition_term": "The Communities"},
    )
    crossheading = IRNode(
        kind=IRNodeKind.CROSSHEADING,
        children=(entry,),
    )
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        children=(crossheading,),
    )
    matches = uk_schedule_partition_schedule_entry_matches(
        [UKCanonicalNodeMatch(schedule, None, 0)],
        p_label="The Communities",
        match_kind_label=uk_match_kind_label,
    )
    assert len(matches) == 1
    assert matches[0].node is entry
    assert matches[0].parent is crossheading


def test_source_carried_appropriate_place_siblings_keep_distinct_payload_terms() -> None:
    """The shared placement formula cannot let one BlockAmendment absorb its sibling."""
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="effect"><Pnumber>1</Pnumber><P1para>
            <Text>In Schedule 1 insert the following definitions at the appropriate places—</Text>
            <BlockAmendment><P3para><Text>“Alpha service” means the Alpha service.</Text></P3para></BlockAmendment>
            <BlockAmendment><P3para><Text>“Beta service” means the Beta service.</Text></P3para></BlockAmendment>
          </P1para></P1>
        </Legislation>
        """
    )
    effect = _effect(affected_provisions="Sch. 1")
    records: list[dict[str, object]] = []
    operations: list[LegalOperation] = []
    for block in [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "BlockAmendment"]:
        operations.extend(
            compile_effect_to_ir_ops(
                effect,
                block,
                source_root=root,
                lowering_rejections_out=records,
                allow_payload_identity_synthesis=False,
            )
        )
    assert [
        op.text_patch.selector.match_text
        for op in operations
        if op.text_patch is not None
    ] == [
        "TEXT_APPROPRIATE_DEFINITION_ENTRY_Alpha service",
        "TEXT_APPROPRIATE_DEFINITION_ENTRY_Beta service",
    ]
    assert all(op.target.path == (("schedule", "1"),) for op in operations)
    assert all(
        op.text_patch is not None
        and op.text_patch.replacement.startswith(("“ Alpha service", "“ Beta service"))
        for op in operations
    )
    assert not any(
        row.get("rule_id") == "uk_effect_source_definition_entry_target_refined"
        for row in records
    )


def test_source_definition_term_context_does_not_authorize_generic_substitution_target() -> None:
    """A quoted definition formula is evidence until a typed carrier owns it."""
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="effect"><Pnumber>1</Pnumber><P1para>
            <Text>In Schedule 1, in the definition of “Alpha service”, for “old” substitute “new”.</Text>
          </P1para></P1>
        </Legislation>
        """
    )
    operations, records = _compile(root, _effect(affected_provisions="Sch. 1"))
    assert len(operations) == 1
    assert operations[0].target.path == (("schedule", "1"),)
    assert not any(
        row.get("rule_id") == "uk_effect_source_definition_entry_target_refined"
        for row in records
    )
