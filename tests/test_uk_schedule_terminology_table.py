"""Source-owned lowering for UK terminology substitution tables."""

import json
from pathlib import Path
import time

from lxml import etree as ET
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.canonicalize import (
    UKCanonicalNodeMatch,
    uk_schedule_partition_schedule_entry_matches,
)
from lawvm.uk_legislation.target_anchors import uk_match_kind_label
from lawvm.uk_legislation.replay_text_apply import (
    _insert_before_anchor_in_definition_entry_text,
    _rewrite_definition_entry_text,
)
from lawvm.uk_legislation.source_definition_fragments import (
    _looks_like_complete_schedule_payload,
    _looks_like_complete_section_payload,
    source_definition_entry_text_fragments,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_RULE_ID = "uk_effect_schedule_terminology_table_word_substitution"
_UNRESOLVED_RULE_ID = f"{_RULE_ID}_unresolved"


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]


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


def _effect(*, affected_provisions: str, effect_type: str = "words substituted") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=f"test-{affected_provisions}",
        effect_type=effect_type,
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
    for op in operations:
        text_patch = op.text_patch
        assert text_patch is not None
        replacement = text_patch.replacement
        assert replacement is not None
        assert replacement.startswith(("“ Alpha service", "“ Beta service"))
    assert not any(
        row.get("rule_id") == "uk_effect_source_definition_entry_target_refined"
        for row in records
    )


def test_source_definition_term_context_refines_named_substitution_target() -> None:
    """A complete named-entry substitution becomes a typed text operation."""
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
    operation = operations[0]
    assert operation.target.path == (
        ("schedule", "1"),
        ("schedule_entry", "Alpha service"),
    )
    assert operation.text_patch is not None
    assert operation.text_patch.selector.match_text == (
        "TEXT_IN_DEFINITION_Alpha service\x1fREPLACE\x1fold"
    )
    assert operation.text_patch.replacement == "new"
    assert any(
        row.get("rule_id")
        == "uk_effect_source_definition_entry_internal_text_substitution"
        and row.get("blocking") is False
        for row in records
    )


def test_source_definition_term_context_does_not_authorize_bare_substitution_target() -> None:
    """A bare quoted substitution has no named-entry ownership witness."""
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="effect"><Pnumber>1</Pnumber><P1para>
            <Text>In Schedule 1, for “old” substitute “new”.</Text>
          </P1para></P1>
        </Legislation>
        """
    )
    operations, records = _compile(root, _effect(affected_provisions="Sch. 1"))
    assert len(operations) == 1
    assert operations[0].target.path == (("schedule", "1"),)
    assert not any(
        row.get("rule_id")
        == "uk_effect_source_definition_entry_internal_text_substitution"
        for row in records
    )


def test_source_definition_entry_for_substitution_accepts_amended_feed_type() -> None:
    root = ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="effect"><Pnumber>1</Pnumber><P1para>
            <Text>In Schedule 1 (definitions), in the entry for “Enactment”, for “old” there shall be substituted the words “new”.</Text>
          </P1para></P1>
        </Legislation>
        """
    )
    amended_fragment = source_definition_entry_text_fragments(
        effect_type="amended",
        extracted_text=(
            "In Schedule 1 (definitions), in the entry for “Enactment”, "
            "for “old” there shall be substituted the words “new”."
        ),
    )
    assert amended_fragment[0]["rule_id"] == (
        "uk_effect_source_definition_entry_internal_text_substitution"
    )
    operations, records = _compile(
        root,
        _effect(affected_provisions="Sch. 1", effect_type="words substituted"),
    )
    assert len(operations) == 1
    assert operations[0].target.path == (
        ("schedule", "1"),
        ("schedule_entry", "Enactment"),
    )
    assert operations[0].text_patch is not None
    assert operations[0].text_patch.selector.match_text == (
        "TEXT_IN_DEFINITION_Enactment\x1fREPLACE\x1fold"
    )
    assert any(
        row.get("rule_id")
        == "uk_effect_source_definition_entry_internal_text_substitution"
        and row.get("blocking") is False
        for row in records
    )


def test_source_definition_entry_substitution_accepts_bounded_etc_qualifier() -> None:
    """The source's ``definition ... etc., for ...`` spelling stays typed."""
    source_text = (
        "32 In Schedule 1 to the Interpretation Act 1978 (words and expressions "
        "defined), in the definition of “police area” etc., for “section 62 of "
        "the Police Act 1964” there shall be substituted “ section 101(1) of "
        "the Police Act 1996 ” ."
    )
    root = _definition_entry_source_root(source_text)
    fragments = source_definition_entry_text_fragments(
        effect_type="amended",
        extracted_text=source_text,
    )
    assert len(fragments) == 1
    assert fragments[0]["source_definition_term"] == "police area"
    assert fragments[0]["source_definition_anchor"] == (
        "section 62 of the Police Act 1964"
    )
    assert fragments[0]["replacement"] == "section 101(1) of the Police Act 1996"

    operations, records = _compile(
        root,
        _effect(
            affected_provisions="Sch. 1",
            effect_type="amended",
        ),
    )
    assert len(operations) == 1
    operation = operations[0]
    assert operation.target.path == (
        ("schedule", "1"),
        ("schedule_entry", "police area"),
    )
    assert operation.text_patch is not None
    assert operation.text_patch.selector.match_text == (
        "TEXT_IN_DEFINITION_police area\x1fREPLACE\x1fsection 62 of the Police Act 1964"
    )
    assert operation.text_patch.replacement == (
        "section 101(1) of the Police Act 1996"
    )
    assert any(
        row.get("rule_id")
        == "uk_effect_source_definition_entry_internal_text_substitution"
        and row.get("blocking") is False
        for row in records
    )


def test_source_definition_entry_etc_qualifier_does_not_cross_sentence_boundary() -> None:
    source_text = (
        "In Schedule 1, in the definition of “police area” etc. unrelated. "
        "For “old” substitute “new”."
    )
    assert source_definition_entry_text_fragments(
        effect_type="amended",
        extracted_text=source_text,
    ) == ()


def _definition_entry_source_root(source_text: str) -> ET._Element:
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P1 id="effect"><Pnumber>1</Pnumber><P1para>
            <Text>{source_text}</Text>
          </P1para></P1>
        </Legislation>
        """
    )


def _definition_entry_parent_source_root(parent_text: str, child_text: str) -> ET._Element:
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}">
          <P2para>{parent_text}
            <P3 id="effect"><Text>{child_text}</Text></P3>
          </P2para>
        </Legislation>
        """
    )


def test_source_definition_entry_text_actions_bind_named_schedule_entries() -> None:
    cases = (
        (
            'In the entry that begins “Police area”, omit “, police authority”.',
            "Police area",
            "TEXT_IN_DEFINITION_Police area\x1fDELETE\x1f, police authority",
            "",
            "uk_effect_source_definition_entry_internal_text_omission",
        ),
        (
            'In Schedule 1, in the definition of “enactment”, before “does” insert '
            '“includes any retained direct EU legislation but”.',
            "enactment",
            "TEXT_IN_DEFINITION_enactment\x1fBEFORE\x1fdoes",
            "includes any retained direct EU legislation but",
            "uk_effect_source_definition_entry_internal_text_insertion",
        ),
        (
            'In Schedule 1, in the definition of “enactment”, for “old” substitute '
            '“new”.',
            "enactment",
            "TEXT_IN_DEFINITION_enactment\x1fREPLACE\x1fold",
            "new",
            "uk_effect_source_definition_entry_internal_text_substitution",
        ),
        (
            'For the definition of “Registered” substitute— “Registered” in relation '
            'to nurses and midwives, means registered in the relevant register.',
            "Registered",
            "TEXT_DEFINITION_ENTRY_Registered",
            '“Registered” in relation to nurses and midwives, means registered in the '
            'relevant register',
            "uk_effect_source_definition_entry_internal_text_substitution",
        ),
        (
            'd in the definition of “enactment”, before “does” insert '
            '“includes any retained direct EU legislation but”, and',
            "enactment",
            "TEXT_IN_DEFINITION_enactment\x1fBEFORE\x1fdoes",
            "includes any retained direct EU legislation but",
            "uk_effect_source_definition_entry_internal_text_insertion",
        ),
        (
            'In Schedule 1, in the entry headed “Construction of certain references '
            'to relationships”, in paragraph (b), after “married to” insert '
            '“, or civil partners of,”.',
            "Construction of certain references to relationships",
            "TEXT_IN_DEFINITION_Construction of certain references to relationships"
            "\x1fAFTER\x1fmarried to",
            "married to, or civil partners of,",
            "uk_effect_source_definition_entry_internal_text_insertion",
        ),
        (
            'After the entry that begins “Police Area” insert— “Police authority” '
            'has the meaning given by sections 50 and 51(4) of the Police (Scotland) Act 1967.',
            "Police Area",
            "TEXT_AFTER_DEFINITION_Police Area",
            '“Police authority” has the meaning given by sections 50 and 51(4) of '
            'the Police (Scotland) Act 1967',
            "uk_effect_source_definition_entry_after_insert",
        ),
        (
            'Before the entry for “The Communities” (but after the italic heading '
            '“Definitions relating to the EU and the United Kingdom’s withdrawal”) '
            'insert— “Assimilated law”, “assimilated direct legislation”, '
            '“assimilated direct minor legislation” and “assimilated direct principal '
            'legislation” have the same meaning as in the European Union '
            '(Withdrawal) Act 2018.',
            "The Communities",
            "TEXT_BEFORE_DEFINITION_The Communities",
            '“Assimilated law”, “assimilated direct legislation”, '
            '“assimilated direct minor legislation” and “assimilated direct principal '
            'legislation” have the same meaning as in the European Union '
            '(Withdrawal) Act 2018',
            "uk_effect_source_definition_entry_before_insert",
        ),
        (
            'Before the definition of “Alpha service” insert— “Assimilated service” '
            'means the service established by the Alpha Service Act 2024.',
            "Alpha service",
            "TEXT_BEFORE_DEFINITION_Alpha service",
            '“Assimilated service” means the service established by the Alpha Service Act 2024',
            "uk_effect_source_definition_entry_before_insert",
        ),
        (
            'In Schedule 1 (definitions), omit the entries for “Retained EU law” and “Retained EU obligation”.',
            "Retained EU law",
            "TEXT_DEFINITION_ENTRY_Retained EU law",
            "",
            "uk_effect_source_definition_entry_repeal",
        ),
    )
    for source_text, term, selector, replacement, rule_id in cases:
        source_lower = source_text.lower()
        if "substitut" in source_lower:
            effect_type = "words substituted"
        elif "omit" in source_lower:
            effect_type = "words omitted"
        else:
            effect_type = "words inserted"
        operations, records = _compile(
            _definition_entry_source_root(source_text),
            _effect(affected_provisions="Sch. 1", effect_type=effect_type),
        )
        expected_operations = (
            2
            if rule_id == "uk_effect_source_definition_entry_repeal"
            else 1
        )
        assert len(operations) == expected_operations
        for operation in operations:
            assert operation.action is StructuralAction.TEXT_PATCH
            assert operation.text_patch is not None
            if expected_operations == 1:
                assert operation.target.path == (("schedule", "1"), ("schedule_entry", term))
                assert operation.text_patch.selector.match_text == selector
                assert operation.text_patch.replacement == replacement
            else:
                assert operation.target.path[-1][0] == "schedule_entry"
                assert operation.text_patch.selector.match_text.startswith(
                    "TEXT_DEFINITION_ENTRY_"
                )
                assert operation.text_patch.replacement == ""
        assert any(
            row.get("rule_id") == rule_id
            and row.get("blocking") is False
            for row in records
        )


_QUOTED_OMISSION_RULE_ID = "uk_effect_schedule_list_entry_quoted_word_omission_rejected"


def test_source_definition_entry_text_classifier_does_not_widen_bare_word_edit() -> None:
    operations, records = _compile(
        _definition_entry_source_root('In Schedule 1, omit “old” and insert “new”.'),
        _effect(affected_provisions="Sch. 1", effect_type="words omitted"),
    )
    assert operations == []
    blocking = [row for row in records if row.get("blocking") is True]
    assert [row.get("rule_id") for row in blocking] == [_QUOTED_OMISSION_RULE_ID]
    assert blocking[0]["reason_code"] == "quoted_word_omission_is_not_schedule_entry_repeal"
    assert blocking[0]["strict_disposition"] == "block"
    assert not any(
        isinstance(rule_id := row.get("rule_id"), str)
        and rule_id.startswith("uk_effect_source_definition_entry_")
        for row in records
    )


def _schedule_list_entry_statute(label: str, entry_texts: tuple[str, ...]) -> IRStatute:
    return IRStatute(
        statute_id="ukpga/1978/30",
        title="Interpretation Act 1978",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label=label,
                children=tuple(
                    IRNode(kind=IRNodeKind.SCHEDULE_ENTRY, text=text) for text in entry_texts
                ),
            ),
        ),
    )


def _replay_entries(base: IRStatute, operations: list[LegalOperation]) -> tuple[list[str], list[str]]:
    adjudications: list[CompileAdjudication] = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base, operations, adjudications_out=adjudications
    )
    return (
        [str(entry.text or "") for entry in replayed.supplements[0].children],
        [row.kind for row in adjudications],
    )


def test_quoted_omission_operand_guard_binds_replay_schedule_entry_deletion() -> None:
    """Replay would delete the entry a quoted omission operand names a prefix of.

    Lowering blocks the operand, so the compiled operation list is empty and
    replay keeps every entry. Replaying the selector lowering refuses shows the
    relation that guard protects at the consumer performing the deletion: the
    entry whose text starts with the operand disappears, and the neighbours
    stay.
    """
    operations, _records = _compile(
        _definition_entry_source_root('In Schedule 1, omit “old” and insert “new”.'),
        _effect(affected_provisions="Sch. 1", effect_type="words omitted"),
    )
    assert operations == []
    base = _schedule_list_entry_statute("1", ("old words forming an entry", "Police Area", "Keep me"))

    guarded_entries, guarded_adjudications = _replay_entries(base, operations)
    assert guarded_entries == ["old words forming an entry", "Police Area", "Keep me"]
    assert guarded_adjudications == []

    unguarded = LegalOperation(
        op_id="uk_test_unguarded_quoted_omission_operand_repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("schedule", "1"),), root="supplements"),
        provenance_tags=(
            "schedule_list_entry_repeal_selector:"
            + json.dumps(
                {
                    "rule_id": "uk_effect_schedule_list_entry_repeal",
                    "anchors": ["old"],
                    "source_anchor_form": "quoted_omission_operand",
                }
            ),
        ),
    )
    unguarded_entries, unguarded_adjudications = _replay_entries(base, [unguarded])
    assert unguarded_entries == ["Police Area", "Keep me"]
    assert unguarded_adjudications == ["uk_replay_schedule_list_entry_repeal_resolved"]

    named_operations, _named_records = _compile(
        _definition_entry_source_root("a omit the entry for “NHS Health Scotland”, and"),
        _effect(affected_provisions="Sch. 3", effect_type="words omitted"),
    )
    assert [operation.action for operation in named_operations] == [StructuralAction.REPEAL]
    named_base = _schedule_list_entry_statute("3", ("Police Area", "NHS Health Scotland", "Keep me"))

    named_entries, named_adjudications = _replay_entries(named_base, named_operations)
    assert named_entries == ["Police Area", "Keep me"]
    assert named_adjudications == ["uk_replay_schedule_list_entry_repeal_resolved"]


@pytest.mark.skipif(
    not _UK_ARCHIVE.exists(),
    reason="UK farchive is not available",
)
def test_real_ukpga_2007_28_substitution_lowers_to_named_definition_entry() -> None:
    """The real London-borough clause keeps its source-owned target and preimage.

    The enacted 1978 base predates the Local Government Act 1992 wording, so
    replay remains a visible chronology residual; this regression proves the
    source phase no longer widens the operation back to the whole Schedule.
    """
    from farchive import Farchive

    archive_path = _UK_ARCHIVE
    diagnostics: list[dict[str, object]] = []
    with Farchive(str(archive_path), readonly=True) as archive:
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1978/30",
            archive=archive,
            effect_diagnostics_out=diagnostics,
        )
    operation = next(
        op
        for op in operations
        if op.op_id == "key-2f73543cb8a3858c9fc3fbf2e414a67f"
    )
    assert operation.target.path == (
        ("schedule", "1"),
        ("schedule_entry", "London borough"),
    )
    assert operation.text_patch is not None
    assert operation.text_patch.selector.match_text == (
        "TEXT_IN_DEFINITION_London borough\x1fREPLACE\x1f"
        "or Part II of the Local Government Act 1992"
    )
    assert any(
        tag == "text_rewrite_rule:uk_effect_source_definition_entry_internal_text_substitution"
        for tag in operation.provenance_tags
    )
    entry_for_operation = next(
        op
        for op in operations
        if op.op_id == "key-54c3cde96c738a82cb15221525b0e02d"
    )
    assert entry_for_operation.target.path == (
        ("schedule", "1"),
        ("schedule_entry", "Enactment"),
    )
    assert entry_for_operation.text_patch is not None
    assert entry_for_operation.text_patch.selector.match_text == (
        "TEXT_IN_DEFINITION_Enactment\x1fREPLACE\x1fretained direct EU"
    )


@pytest.mark.skipif(
    not _UK_ARCHIVE.exists(),
    reason="UK farchive is not available",
)
def test_real_ukpga_2018_16_direct_after_inserts_keep_payload_boundary() -> None:
    """Direct P3 rows must not inherit their sibling letter/instruction text."""
    from farchive import Farchive

    archive_path = _UK_ARCHIVE
    with Farchive(str(archive_path), readonly=True) as archive:
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1978/30",
            archive=archive,
        )

    expected = {
        "key-ee9bb012791f68dc429bcad4b662988d": (
            "Corporation Tax Acts;",
            "Corporation Tax Acts; E.C.S.C. Treaty; E.E.C. Treaty; ,",
        ),
        "key-b533f1a90c997ffba0fd2d0f2fa450c8": (
            "Income Tax Acts;",
            'Income Tax Acts; Member (in the expression “member State”);',
        ),
        "key-ea4549e861a8ce117704c5798c3aaa43": (
            "The Tax Acts",
            "The Tax Acts; The Treaties or the EU Treaties",
        ),
    }
    for op_id, (match_text, replacement) in expected.items():
        operation = next(op for op in operations if op.op_id == op_id)
        assert operation.target.path == (("section", "24"), ("subsection", "4"))
        assert operation.text_patch is not None
        assert operation.text_patch.selector.match_text == match_text
        assert operation.text_patch.replacement == replacement
        assert "after" not in replacement.lower()
        assert "insert" not in replacement.lower()


def test_source_definition_entry_text_classifier_rejects_material_trailing_clause() -> None:
    operations, records = _compile(
        _definition_entry_source_root(
            'In Schedule 1, in the definition of “enactment”, before “does” insert '
            '“includes any retained direct EU legislation but”, subject to paragraph 3.'
        ),
        _effect(affected_provisions="Sch. 1", effect_type="words inserted"),
    )
    assert operations
    assert operations[0].action is StructuralAction.INSERT
    assert operations[0].target.path == (("schedule", "1"),)
    assert not any(
        row.get("rule_id") == "uk_effect_source_definition_entry_internal_text_insertion"
        for row in records
    )


def test_source_definition_substitution_classifier_is_bounded_on_adversarial_text() -> None:
    """The named-entry substitution recognizer stays linear on long near-misses."""
    adversarial = (
        "In Schedule 1, "
        + ("in the definition of “" + ("x" * 480) + " for “old" ) * 24
    )
    started = time.perf_counter()
    fragments = source_definition_entry_text_fragments(
        effect_type="words substituted",
        extracted_text=adversarial,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert fragments == ()
    assert elapsed_ms < 100, f"definition substitution classifier took {elapsed_ms:.1f} ms"


def test_complete_schedule_payload_stays_structural_not_definition_leaf() -> None:
    """A quoted ``means`` clause inside a schedule is not a leaf definition edit."""

    complete_schedule = (
        "SCHEDULE 13 Special sentence for offenders of particular concern: "
        "offences PART 1 Offences involving terrorism "
        "1 An offence under the Terrorism Act 2000— "
        "‘terrorist offence’ means an offence with a terrorist connection. "
        "PART 2 Sexual offences 10 An offence under the Sexual Offences Act 2003."
    )
    assert _looks_like_complete_schedule_payload(complete_schedule)
    assert not _looks_like_complete_schedule_payload(
        "‘terrorist offence’ means an offence with a terrorist connection."
    )


def test_complete_section_payload_stays_structural_not_definition_leaf() -> None:
    """A numbered section body remains a structural replacement payload."""

    complete_section = (
        "Failure to make return for income tax and capital gains tax. "
        "93 1 This section applies where a person has been required to deliver "
        "a return. 2 The taxpayer shall be liable to a penalty. "
        "3 If the taxpayer fails to comply, a further penalty may be imposed."
    )
    assert _looks_like_complete_section_payload(complete_section)
    assert not _looks_like_complete_section_payload(
        '“filing date” means the day mentioned in section 8.'
    )


def test_source_definition_entry_repeal_requires_typed_parent_context() -> None:
    positive_root = _definition_entry_parent_source_root(
        "In Schedule 1 (words and expressions defined)—",
        'e omit the entry for “Alpha” and “Beta”;',
    )
    positive_ops, positive_records = _compile(
        positive_root,
        _effect(affected_provisions="Sch. 1", effect_type="words omitted"),
    )
    assert len(positive_ops) == 2
    assert all(op.action is StructuralAction.TEXT_PATCH for op in positive_ops)
    assert any(
        row.get("rule_id") == "uk_effect_source_definition_entry_repeal"
        and row.get("blocking") is False
        for row in positive_records
    )

    index_root = _definition_entry_parent_source_root(
        "In Schedule 4 (index of defined expressions)—",
        'e omit the entry for “Alpha” and “Beta”;',
    )
    index_ops, index_records = _compile(
        index_root,
        _effect(affected_provisions="Sch. 4", effect_type="words omitted"),
    )
    assert len(index_ops) == 1
    assert index_ops[0].action is StructuralAction.REPEAL
    assert not any(
        row.get("rule_id") == "uk_effect_source_definition_entry_repeal"
        for row in index_records
    )


def test_definition_entry_before_anchor_rewrite_preserves_typed_entry_boundary() -> None:
    rewritten, applied = _insert_before_anchor_in_definition_entry_text(
        '“enactment” means any instrument having effect in the United Kingdom which '
        'does not include retained EU law.',
        term="enactment",
        anchor="does",
        replacement="includes any retained direct EU legislation but",
        allow_punctuation_spacing=True,
        allow_word_punctuation_elision=True,
    )
    assert applied
    assert (
        rewritten
        == '“enactment” means any instrument having effect in the United Kingdom which '
        'includes any retained direct EU legislation but does not include retained EU law.'
    )


def test_definition_entry_rewrite_records_unique_drafting_article_variant() -> None:
    rewritten = _rewrite_definition_entry_text(
        '“the filing date” means the day mentioned in section 8; '
        '“other” means another thing.',
        term="filing date",
        replacement="the day fixed by section 8(1A)",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert rewritten.applied
    assert rewritten.text.startswith("the day fixed by section 8(1A)")
    assert '“other” means another thing.' in rewritten.text
    assert rewritten.recovery_rule_ids == (
        "uk_replay_definition_entry_article_normalized",
    )


def test_definition_entry_rewrite_rejects_ambiguous_drafting_article_variants() -> None:
    original = (
        '“the filing date” means the first day; '
        '“the filing date” means the second day;'
    )
    rewritten = _rewrite_definition_entry_text(
        original,
        term="filing date",
        replacement="NEW",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )

    assert not rewritten.applied
    assert rewritten.text == original
    assert rewritten.recovery_rule_ids == ()


def test_definition_entry_rewrite_handles_quoted_alias_group_and_negative_predicate() -> None:
    text = (
        '“ Retained EU law ”, “ retained direct minor EU legislation ”, '
        '“IP completion day” (and related expressions) have the same meaning '
        'as in the European Union (Withdrawal Agreement) Act 2020; '
        '“ Enactment ” does not include an enactment under an Act of the '
        'Scottish Parliament.'
    )
    rewritten = _rewrite_definition_entry_text(
        text,
        term="Retained EU law",
        replacement="",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    assert rewritten.applied
    assert "Retained EU law" not in rewritten.text
    assert "retained direct minor EU legislation" not in rewritten.text
    assert "Enactment" in rewritten.text

    negative = _rewrite_definition_entry_text(
        text,
        term="Enactment",
        replacement="“ Enactment ” includes retained EU legislation",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    assert negative.applied
    assert "does not include" not in negative.text


def test_definition_entry_repeal_does_not_consume_following_sibling() -> None:
    rewritten = _rewrite_definition_entry_text(
        '“first” means one; “second” means two;',
        term="first",
        replacement="",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    assert rewritten.applied
    assert rewritten.text == '“second” means two;'
