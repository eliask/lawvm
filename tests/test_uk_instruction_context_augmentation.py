"""Parent instruction context can recover bare payload fragments for lowering.

When UK source extraction selects a single enumerated child of a multi-item
amendment container, the child text has no action verb.  If the parent
container supplies a clear instruction, lowering prepends it, emits an
observation, and parses the combined text into a typed text patch.
"""
from typing import Any

from lxml import etree as ET
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import LegalOperation
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import (
    UKEffectRecord,
    load_effects_for_statute_from_archive,
)
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

_RULE_ID = "uk_effect_source_payload_instruction_context_augmented"

def _effect(
    effect_type: str = "substituted", *, affected_provisions: str = "s. 5"
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="e1",
        effect_type=effect_type,
        applied=True,
        requires_applied=False,
        modified="2024-01-01",
        affected_uri="/id/ukpga/1996/5/section/5",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1996",
        affected_number="5",
        affected_provisions=affected_provisions,
        affecting_uri="/id/ukpga/2024/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2024",
        affecting_number="1",
        affecting_provisions="s. 2",
        affecting_title="Example Act 2024",
        in_force_dates=[{"date": "2024-02-01", "prospective": "false"}],
    )

def _source_root_with_extracted_item() -> tuple[ET._Element, ET._Element]:
    root = ET.fromstring(
        f"""
        <Body xmlns="{_LEG_NS}">
          <P1>
            <Pnumber>1</Pnumber>
            <Text>In section 5, for “old words” substitute—</Text>
            <BlockAmendment>
              <P2>
                <Pnumber>a</Pnumber>
                <Text>“new words”</Text>
              </P2>
            </BlockAmendment>
          </P1>
        </Body>
        """
    )
    extracted_el = root.find(".//{http://www.legislation.gov.uk/namespaces/legislation}P2")
    assert extracted_el is not None
    return root, extracted_el

def test_bare_payload_fragment_is_augmented_with_parent_instruction() -> None:
    records: list[dict[str, Any]] = []
    root, extracted_el = _source_root_with_extracted_item()

    ops = compile_effect_to_ir_ops(
        _effect("words substituted"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=records,
    )

    assert _RULE_ID in {r["rule_id"] for r in records}
    assert any(
        r.get("rule_id") == _RULE_ID
        and "old words" in str(r.get("augmented_text_preview", ""))
        and "new words" in str(r.get("augmented_text_preview", ""))
        for r in records
    )
    assert len(ops) == 1
    op = ops[0]
    assert isinstance(op, LegalOperation)
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "old words"
    assert op.text_patch.replacement == "new words"

def test_payload_with_own_action_verb_is_not_augmented() -> None:
    """When the extracted fragment already contains an action word, no augmentation."""
    records: list[dict[str, Any]] = []
    root = ET.fromstring(
        f"""
        <Body xmlns="{_LEG_NS}">
          <P1>
            <Pnumber>1</Pnumber>
            <Text>Miscellaneous amendments.</Text>
            <BlockAmendment>
              <P2>
                <Pnumber>a</Pnumber>
                <Text>In section 5, for “old words” substitute “new words”.</Text>
              </P2>
            </BlockAmendment>
          </P1>
        </Body>
        """
    )
    extracted_el = root.find(
        ".//{http://www.legislation.gov.uk/namespaces/legislation}P2"
    )
    assert extracted_el is not None

    ops = compile_effect_to_ir_ops(
        _effect("substituted"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=records,
    )

    assert _RULE_ID not in {r["rule_id"] for r in records}
    assert len(ops) == 1

def _source_root_with_omission_item(
    *,
    selected: str = "a",
) -> tuple[ET._Element, ET._Element]:
    root = ET.fromstring(
        f"""
        <Body xmlns="{_LEG_NS}">
          <P2para>
            In section 196 (term of sentence etc), omit—
            <P3 id="item-a"><Pnumber>a</Pnumber><Text>the reference to sections 181 and 182 of the Criminal Justice Act 2003;</Text></P3>
            <P3 id="item-b"><Pnumber>b</Pnumber><Text>an unqualified sibling payload;</Text></P3>
          </P2para>
        </Body>
        """
    )
    extracted_el = root.find(f".//{{{_LEG_NS}}}P3[@id='item-{selected}']")
    assert extracted_el is not None
    return root, extracted_el

def test_first_omission_child_uses_scoped_parent_prefix_and_plural_reference() -> None:
    records: list[dict[str, Any]] = []
    root, extracted_el = _source_root_with_omission_item()

    ops = compile_effect_to_ir_ops(
        _effect("words omitted", affected_provisions="s. 196"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )

    assert len(ops) == 1
    assert isinstance(ops[0], LegalOperation)
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == "sections 181 and 182"
    assert ops[0].text_patch.replacement is None
    assert not [record for record in records if record.get("blocking")]
    assert any(
        record.get("rule_id") == _RULE_ID
        and "omit— the reference to sections 181 and 182" in str(
            record.get("augmented_text_preview", "")
        )
        and "custody plus order" not in str(record.get("augmented_text_preview", ""))
        for record in records
    )

def test_later_omission_child_does_not_inherit_sibling_payload() -> None:
    records: list[dict[str, Any]] = []
    root, extracted_el = _source_root_with_omission_item(selected="b")

    ops = compile_effect_to_ir_ops(
        _effect("words omitted", affected_provisions="s. 196"),
        extracted_el,
        sequence=0,
        source_root=root,
        lowering_rejections_out=records,
        allow_payload_identity_synthesis=False,
    )

    assert ops == []
    assert any(
        record.get("rule_id") == "uk_effect_source_payload_without_instruction_context_rejected"
        and record.get("blocking") is True
        for record in records
    )
    assert not any(record.get("rule_id") == _RULE_ID for record in records)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2012_10_plural_section_reference_omission_lowers() -> None:
    """Archive witness: LASPO 2012 Sch. 10 para. 41(2)(a)."""
    from farchive import Farchive

    effect_id = "key-abab624f663669f1a954e1d91a5bb1d8"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/2006/52", archive)
            if effect.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        records: list[dict[str, Any]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=records,
                allow_payload_identity_synthesis=False,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert len(ops) == 1
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == "sections 181 and 182"
    assert ops[0].text_patch.replacement is None
    assert not [record for record in records if record.get("blocking")]
