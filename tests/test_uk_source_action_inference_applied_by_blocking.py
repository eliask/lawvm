"""§1.11 regression: non-textual modification effect types (``applied by…``,
``applied (with modifications)``, ``modified``, ``excluded``, ``restricted``,
``disapplied``) MUST NOT acquire ``action='repeal'`` / ``action='replace'`` /
``action='insert'`` from a free-text surface predicate.

Before this fix, when the effect_type wasn't matched by ``_UK_EFFECT_TYPE_ACTIONS``
(``_uk_effect_type_action`` returned ``None``) and the source schedule contained
the word "repeal" or "omit", the substring predicate at
``source_action_inference.infer_uk_effect_action_from_source`` (line ~397)
silently inferred ``action='repeal'``. That is the forbidden §1.11 shape:
a surface predicate authorizing legal state. The same suffix-sniff let
``applied by 2010 c. 8, Sch 7A para. 36(6) (as inserted)`` effects on
``ukpga/2006/46`` + ``ukpga/1970/9`` lower as a structural REPEAL of the
affected scope even though the modifying Schedule text is the variant body of
a non-textual modification overlay.

``is_uk_non_textual_modification_effect_type`` (mirrors
``source_adjudication._is_uk_non_textual_modification_effect_type``) is the
typed prefilter; on a non-textual effect_type with no canonical action, the
inference lane emits ``uk_effect_applied_by_action_inference_blocked`` and
returns ``blocked=True`` — the row stays visible on the evidence plane (§1.8
conservation) but no structural op is emitted against the principal text.
"""
from __future__ import annotations

from dataclasses import replace
from lxml import etree as ET

from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_actions import (
    is_uk_non_textual_modification_effect_type,
)
from lawvm.uk_legislation.source_action_inference import (
    infer_uk_effect_action_from_source,
    parse_uk_source_action_instruction,
)
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops


_APPLIED_BY_SCHEDULE_TEXT = (
    "SCHEDULE 7A TRANSITIONAL PROVISIONS Application of amendments "
    "1 In section 75 (interpretation), in subsection (2), repeal the "
    "definition of \"constituent authority\"; insert— \"constituent "
    "authority\" means the body referred to in section 4A(2)"
)


def _applied_by_effect(effect_type: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_applied_by_action_inference_blocked",
        effect_type=effect_type,
        applied=True,
        requires_applied=True,
        modified="",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="Act",
        affecting_uri="/id/uksi/2008/373",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2008",
        affecting_number="373",
        affecting_provisions="reg. 4A(2)",
        affecting_title=(
            "The Test Regulations (Amendment) (No. 2) Regulations 2008"
        ),
        in_force_dates=[{"date": "2009-04-06", "prospective": "false"}],
    )


def _schedule(text: str) -> ET._Element:
    el = ET.Element("Schedule")
    p = ET.SubElement(el, "Text")
    p.text = text
    return el


def test_detector_matches_non_textual_verbs() -> None:
    """Mirror ``source_adjudication._is_uk_non_textual_modification_effect_type``:
    the closed verb vocabulary + the (as ...)/with-modifications paren suffix."""
    assert is_uk_non_textual_modification_effect_type("applied by 2010 c. 8, Sch 7A para. 36(6) (as inserted)")
    assert is_uk_non_textual_modification_effect_type("applied (with modifications)")
    assert is_uk_non_textual_modification_effect_type("modified")
    assert is_uk_non_textual_modification_effect_type("modified (temp.)")
    assert is_uk_non_textual_modification_effect_type("excluded (temp.)")
    assert is_uk_non_textual_modification_effect_type("restricted")
    assert is_uk_non_textual_modification_effect_type("disapplied")


def test_detector_rejects_textual_verbs() -> None:
    assert not is_uk_non_textual_modification_effect_type("repealed")
    assert not is_uk_non_textual_modification_effect_type("repealed in part")
    assert not is_uk_non_textual_modification_effect_type("words substituted")
    assert not is_uk_non_textual_modification_effect_type("entry inserted")
    assert not is_uk_non_textual_modification_effect_type("")
    assert not is_uk_non_textual_modification_effect_type("omitted")


def test_applied_by_with_repeal_text_blocks_action_inference() -> None:
    """§1.11 liveness production-lane test: an ``applied by … (as inserted)``
    effect_type with source text containing the word "repeal" must NOT lower to
    action='repeal'. The substring predicate at line ~397 used to do exactly
    that; the audit now blocks before reaching the predicate."""
    rejections: list[dict[str, object]] = []
    inference = infer_uk_effect_action_from_source(
        effect=_applied_by_effect("applied by 2010 c. 8, Sch 7A para. 36(6) (as inserted)"),
        effect_type="applied by 2010 c. 8, sch 7a para. 36(6) (as inserted)",
        initial_action=None,
        extracted_el=_schedule(_APPLIED_BY_SCHEDULE_TEXT),
        extracted_text=_APPLIED_BY_SCHEDULE_TEXT,
        source_root=None,
        lowering_rejections_out=rejections,
    )
    assert inference.blocked is True
    assert inference.action is None
    rule_ids = {str(r.get("rule_id")) for r in rejections}
    assert "uk_effect_applied_by_action_inference_blocked" in rule_ids
    rejection = next(
        r
        for r in rejections
        if r.get("rule_id") == "uk_effect_applied_by_action_inference_blocked"
    )
    assert rejection.get("family") == "applicability_scope"
    assert rejection.get("blocking") is True
    assert rejection.get("reason_code") == "non_textual_modification_overlay"
    assert rejection.get("effect_type_normalized") == (
        "applied by 2010 c. 8, sch 7a para. 36(6) (as inserted)"
    )


def test_modified_with_omit_text_blocks_action_inference() -> None:
    """Same shape for a bare ``modified`` effect_type that the legacy predicate
    would have inferred as action='repeal' from the word 'omit' in schedule text."""
    rejections: list[dict[str, object]] = []
    inference = infer_uk_effect_action_from_source(
        effect=_applied_by_effect("modified"),
        effect_type="modified",
        initial_action=None,
        extracted_el=_schedule(_APPLIED_BY_SCHEDULE_TEXT),
        extracted_text=_APPLIED_BY_SCHEDULE_TEXT,
        source_root=None,
        lowering_rejections_out=rejections,
    )
    assert inference.blocked is True
    assert inference.action is None
    rule_ids = {str(r.get("rule_id")) for r in rejections}
    assert "uk_effect_applied_by_action_inference_blocked" in rule_ids


def test_empty_effect_type_with_repeal_text_still_infers_repeal() -> None:
    """Negative control — the §1.11 fix MUST NOT widen to plain empty
    effect_type. An empty effect_type with real operative 'repeal' source text
    is the canonical missing-action inference path: action='repeal' is the
    expected outcome."""
    rejections: list[dict[str, object]] = []
    plain_text = (
        "1 In section 4, repeal subsection (3); the words repealed are no longer "
        "in force."
    )
    inference = infer_uk_effect_action_from_source(
        effect=_applied_by_effect(""),
        effect_type="",
        initial_action=None,
        extracted_el=_schedule(plain_text),
        extracted_text=plain_text,
        source_root=None,
        lowering_rejections_out=rejections,
    )
    # Empty effect_type is the canonical missing-action inference path; the
    # substring predicate here is the typed prefilter that owns this surface.
    assert inference.action == "repeal"
    assert inference.blocked is False
    assert "uk_effect_applied_by_action_inference_blocked" not in {
        str(r.get("rule_id")) for r in rejections
    }


def test_source_action_recognizer_rejects_contextual_mentions_and_accepts_formulas() -> None:
    """The routing surface is not replay authority (§1.11).

    Contextual/negated mentions and date ranges must remain unresolved, while
    the bounded amendment productions admit the typed action family.
    """
    assert parse_uk_source_action_instruction(
        "These provisions replace the earlier wording in practice."
    ) is None
    assert parse_uk_source_action_instruction(
        "The Act does not repeal any provision; it preserves the old law."
    ) is None
    assert parse_uk_source_action_instruction(
        "This section has effect from 1 April to 2 April."
    ) is None
    assert parse_uk_source_action_instruction(
        "Schedule 2 makes consequential changes and refers to the repeal of section 5."
    ) is None
    repeal = parse_uk_source_action_instruction("In section 4, repeal subsection (3).")
    replacement = parse_uk_source_action_instruction(
        "In section 4, for subsection (3) substitute— ‘new text’."
    )
    insertion = parse_uk_source_action_instruction(
        "After subsection (3) insert— ‘new text’."
    )
    definition_list_insertion = parse_uk_source_action_instruction(
        "At the appropriate place in Schedule 1 (list of definitions) insert— "
        "‘British overseas territory’ has the same meaning as in the British "
        "Nationality Act 1981."
    )
    assert repeal is not None and repeal.action == "repeal"
    assert replacement is not None and replacement.action == "replace"
    assert insertion is not None and insertion.action == "insert"
    assert definition_list_insertion is not None
    assert definition_list_insertion.action == "insert"


def test_source_action_recognizer_does_not_promote_contextual_appropriate_place_text() -> None:
    assert parse_uk_source_action_instruction(
        "The earlier Act refers to the appropriate place in Schedule 1, but no "
        "insertion is made by this provision."
    ) is None


def test_source_parent_definition_action_inference_reaches_compiler() -> None:
    """A carried definition payload gets its verb from the typed parent row.

    The production compiler must not require the ``BlockAmendment`` payload to
    repeat ``insert``: CLML frequently puts the action formula on the enclosing
    P2 row.  The parent witness is admitted, lowered to one definition-entry
    text patch, and remains visible as a non-blocking source-context finding.
    """
    source_root = ET.fromstring(
        """
        <Legislation>
          <Body>
            <P1 id="schedule-6-paragraph-9">
              <Pnumber>9</Pnumber>
              <P1para>
                <P2 id="schedule-6-paragraph-9-14">
                  <Pnumber>14</Pnumber>
                  <P2para>
                    <Text>In section 31(1), after the definition of “police force” there is inserted—</Text>
                    <BlockAmendment>
                      <P3para><Text>“police member” means a person appointed as such;</Text></P3para>
                    </BlockAmendment>
                  </P2para>
                </P2>
              </P1para>
            </P1>
          </Body>
        </Legislation>
        """
    )
    extracted_el = source_root.find(".//BlockAmendment")
    assert extracted_el is not None
    effect = _applied_by_effect("")
    effect = replace(
        effect,
        effect_id="uk_test_source_parent_definition_insert",
        affected_uri="/id/asp/2000/11",
        affected_class="ScottishAct",
        affected_year="2000",
        affected_number="11",
        affected_provisions="s. 31(1)",
        affecting_uri="/id/asp/2006/10",
        affecting_class="ScottishAct",
        affecting_year="2006",
        affecting_number="10",
        affecting_provisions="sch. 6 para. 9(14)",
        affecting_title="Police, Public Order and Criminal Justice (Scotland) Act 2006",
    )
    observations: list[dict[str, object]] = []

    ops = compile_effect_to_ir_ops(
        effect,
        extracted_el,
        sequence=0,
        lowering_rejections_out=observations,
        source_root=source_root,
    )

    assert len(ops) == 1
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == (
        "TEXT_AFTER_DEFINITION_police force"
    )
    assert any(
        row.get("rule_id") == "uk_effect_source_parent_definition_action_inferred"
        and row.get("blocking") is False
        for row in observations
    )


def test_source_parent_definition_substitution_action_is_typed_and_bounded() -> None:
    """A malformed quoted old term cannot make the replacement selector greedy."""
    source_root = ET.fromstring(
        """
        <Legislation>
          <Body>
            <P1 id="schedule-5-paragraph-7">
              <Pnumber>7</Pnumber>
              <P1para>
                <P2 id="schedule-5-paragraph-7-1">
                  <Pnumber>1</Pnumber>
                  <P2para>
                    <Text>For the definition of “Registered” in relation to nurses, midwives and health visitors there shall be substituted—</Text>
                    <BlockAmendment>
                      <P3para><Text>“Registered” in relation to nurses and midwives, means registered in the register maintained under article 5;</Text></P3para>
                    </BlockAmendment>
                  </P2para>
                </P2>
              </P1para>
            </P1>
          </Body>
        </Legislation>
        """
    )
    extracted_el = source_root.find(".//BlockAmendment")
    assert extracted_el is not None
    rejections: list[dict[str, object]] = []
    inference = infer_uk_effect_action_from_source(
        effect=_applied_by_effect(""),
        effect_type="",
        initial_action=None,
        extracted_el=extracted_el,
        extracted_text=(
            "“Registered” in relation to nurses and midwives, means registered "
            "in the register maintained under article 5;"
        ),
        source_root=source_root,
        lowering_rejections_out=rejections,
    )
    assert inference.action == "replace"
    assert inference.source_action_witness is not None
    assert any(
        row.get("rule_id") == "uk_effect_source_parent_definition_action_inferred"
        and row.get("blocking") is False
        for row in rejections
    )


def test_unresolved_source_action_is_blocked_through_compiler() -> None:
    """Guard-liveness: contextual action words cannot reach replay lowering."""
    source = "The Act does not repeal any provision; it preserves the old law."
    effect = UKEffectRecord(
        effect_id="uk_test_contextual_source_action_rejected",
        effect_type="",
        applied=True,
        requires_applied=True,
        modified="2020-01-01",
        affected_uri="/id/ukpga/2000/1/section/4/subsection/3",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions="s. 4(3)",
        affecting_uri="/id/ukpga/2020/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Test Act",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    lowering_records: list[dict[str, object]] = []
    ops = compile_effect_to_ir_ops(
        effect,
        _schedule(source),
        lowering_rejections_out=lowering_records,
    )
    assert ops == []
    rejection = next(
        row
        for row in lowering_records
        if row.get("rule_id") == "uk_effect_source_action_inference_unresolved_rejected"
    )
    assert rejection["blocking"] is True
    assert rejection["reason_code"] == "source_action_instruction_unresolved"
    assert rejection["source_text_preview"] == source[:320]


def test_canonical_repeal_effect_type_with_omit_text_uses_dict() -> None:
    """The closed vocabulary ``_UK_EFFECT_TYPE_ACTIONS`` entry for ``repealed``
    / ``omitted`` still maps to action='repeal'. The §1.11 prefilter only kicks
    in for non-textual-modification effect types whose verb is OUTSIDE the
    closed vocabulary (applied/modified/excluded/restricted/disapplied)."""
    rejections: list[dict[str, object]] = []
    plain_text = "1 In section 4, omit subsection (3)."
    inference = infer_uk_effect_action_from_source(
        effect=_applied_by_effect("repealed"),
        effect_type="repealed",
        initial_action=None,
        extracted_el=_schedule(plain_text),
        extracted_text=plain_text,
        source_root=None,
        lowering_rejections_out=rejections,
    )
    assert inference.action == "repeal"
    assert inference.blocked is False
    assert "uk_effect_applied_by_action_inference_blocked" not in {
        str(r.get("rule_id")) for r in rejections
    }
