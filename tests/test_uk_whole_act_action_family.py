"""A whole-Act target lowers only when source names an unqualified repeal.

An effects-feed row aimed at the whole Act does not replace or extend the Act
with one source provision, does not repeal it when the feed says only part is
repealed, and does not repeal it when the instruction keeps a limited part
("apart from section 1(1)", "so far as relating to"). Those rows stay typed
residuals. An exact sentence naming the whole Act or the affected title still
admits a repeal.
"""

from lxml import etree as ET

import pytest

from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.xml_helpers import _text_content

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_ACTION_FAMILY_RULE = "uk_effect_whole_act_action_family_rejected"
_PARTIAL_RULE = "uk_effect_partial_whole_act_repeal_rejected"
_WHOLE_ACT_SCOPE_RULE = "uk_effect_whole_act_repeal_scope_not_explicit_rejected"
_WHOLE_ACT_ADMIT_RULE = "uk_effect_whole_act_repeal_explicit_source_scope_admitted"
_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]

_AMENDED_SUBSTITUTION = (
    "For the words “the Commission” wherever they appear there shall be "
    "substituted the words “the Agency”."
)
_APART_FROM_REPEAL = (
    "The Radioactive Material (Road Transport) Act 1991, apart from section 1(1), is repealed."
)
_LIMITED_CESSATION = (
    "The Highlands and Islands Shipping Services Act 1960 (c. 31) "
    "(financial and other assistance to those concerned with providing sea "
    "transport services for the Highlands and Islands), so far as relating to "
    "the provision of that assistance by the Scottish Ministers, ceases to have effect."
)


def _compile(
    effect_type: str, text: str, *, affected_title: str = ""
) -> tuple[list, list[dict]]:
    extracted_el = ET.fromstring(
        f"""
        <P1 xmlns="{_LEG_NS}" id="schedule-1-paragraph-1">
          <Pnumber>1</Pnumber>
          <Text>{text}</Text>
        </P1>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk_test_whole_act_action_family",
        effect_type=effect_type,
        applied=True,
        requires_applied=True,
        modified="2013-12-18",
        affected_uri="/id/ukpga/1991/27",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1991",
        affected_number="27",
        affected_provisions="Act",
        affected_title=affected_title,
        affecting_uri="/id/ukpga/2013/32",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2013",
        affecting_number="32",
        affecting_provisions="Sch. 12 para. 63(1)",
        affecting_title="Energy Act 2013",
    )
    records: list[dict] = []
    ops = compile_effect_to_ir_ops(
        effect, extracted_el, sequence=0, lowering_rejections_out=records
    )
    return ops, records


def _rejection(records: list[dict], rule_id: str) -> dict:
    return next(record for record in records if record["rule_id"] == rule_id)


def test_amended_whole_act_substitution_does_not_replace_the_act() -> None:
    ops, records = _compile("amended", _AMENDED_SUBSTITUTION)
    assert ops == []
    rejection = _rejection(records, _ACTION_FAMILY_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
    assert rejection["reason_code"] == "whole_act_target_non_repeal_action"
    assert rejection["action"] == "replace"
    assert rejection["target"] == "/whole_act"
    assert "the Commission" in rejection["extracted_text_preview"]


def test_repealed_in_part_apart_from_section_does_not_repeal_the_act() -> None:
    ops, records = _compile("repealed in part", _APART_FROM_REPEAL)
    assert ops == []
    rejection = _rejection(records, _PARTIAL_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
    assert rejection["reason_code"] == "partial_whole_act_repeal_unsupported"
    assert "apart from section 1(1)" in rejection["extracted_text_preview"]


def test_so_far_as_relating_to_cessation_does_not_repeal_the_act() -> None:
    ops, records = _compile("ceases to have effect", _LIMITED_CESSATION)
    assert ops == []
    rejection = _rejection(records, _WHOLE_ACT_SCOPE_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
    assert rejection["reason_code"] == (
        "whole_act_repeal_lacks_explicit_unqualified_source_scope"
    )
    assert "so far as relating to" in rejection["extracted_text_preview"]


@pytest.mark.parametrize(
    "text", ["The whole Act is repealed.", "The whole Act is repealed"]
)
def test_closed_whole_act_repeal_still_lowers(text: str) -> None:
    ops, records = _compile("repealed", text)
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].target.special is FacetKind.WHOLE_ACT
    rule_ids = {record["rule_id"] for record in records}
    assert _ACTION_FAMILY_RULE not in rule_ids
    assert _PARTIAL_RULE not in rule_ids
    assert _rejection(records, _WHOLE_ACT_ADMIT_RULE)["admission_basis"] == (
        "explicit_whole_act_sentence"
    )


def test_exact_affected_title_sentence_is_an_explicit_whole_act_repeal() -> None:
    ops, records = _compile(
        "repealed",
        "The Administration of Justice (Appeals) Act 1934 is repealed.",
        affected_title="Administration of Justice (Appeals) Act 1934",
    )
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert _rejection(records, _WHOLE_ACT_ADMIT_RULE)["admission_basis"] == (
        "exact_affected_title_sentence"
    )


def test_qualified_title_sentence_is_not_a_whole_act_repeal() -> None:
    ops, records = _compile(
        "repealed",
        "The Administration of Justice (Appeals) Act 1934, except section 2, is repealed.",
        affected_title="Administration of Justice (Appeals) Act 1934",
    )
    assert ops == []
    rejection = _rejection(records, _WHOLE_ACT_SCOPE_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"


def test_title_witness_must_end_in_a_closed_act_year() -> None:
    ops, records = _compile(
        "repealed",
        "The Example Act 1991, apart from section 1(1) is repealed.",
        affected_title="Example Act 1991, apart from section 1(1)",
    )
    assert ops == []
    rejection = _rejection(records, _WHOLE_ACT_SCOPE_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"


def test_jurisdiction_brackets_before_act_year_remain_a_valid_short_title() -> None:
    ops, records = _compile(
        "repealed",
        "The Example (Scotland) Act 1991 is repealed.",
        affected_title="Example (Scotland) Act 1991",
    )
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert _rejection(records, _WHOLE_ACT_ADMIT_RULE)["admission_basis"] == (
        "exact_affected_title_sentence"
    )


@pytest.mark.parametrize(
    ("effect_type", "text", "rule_id"),
    [
        ("amended", _AMENDED_SUBSTITUTION, _ACTION_FAMILY_RULE),
        ("repealed in part", _APART_FROM_REPEAL, _PARTIAL_RULE),
        ("ceases to have effect", _LIMITED_CESSATION, _WHOLE_ACT_SCOPE_RULE),
    ],
)
def test_strict_profile_rejects_whole_act_rows_that_are_not_an_unlimited_repeal(
    monkeypatch, effect_type: str, text: str, rule_id: str
) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    ops, records = _compile(effect_type, text)
    assert ops == []
    rejection = _rejection(records, rule_id)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"


def _compile_real(
    statute_id: str, effect_id: str
) -> tuple[list, list[dict], str, bool]:
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effect = next(
            item
            for item in load_effects_for_statute_from_archive(statute_id, archive)
            if item.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            has_table = bool(
                selection.extracted_el is not None
                and selection.extracted_el.xpath(
                    './/*[local-name()="table" or local-name()="Tabular"]'
                )
            )
            records: list[dict] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                source_metadata_only=selection.source_context.source_metadata_only,
                lowering_rejections_out=records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
    assert selection.extracted_el is not None
    return ops, records, _text_content(selection.extracted_el), has_table


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_1991_27_apart_from_repeal_stays_residual() -> None:
    """Energy Act 2013 Sch. 12 para. 63(1) repeals the Radioactive Material
    (Road Transport) Act 1991 apart from section 1(1). The feed calls that
    "repealed in part" of the whole Act; it must not repeal section 1(1)."""
    ops, records, text, _ = _compile_real(
        "ukpga/1991/27", "key-80ee9ad89a9794b23162ff93c3cb79b4"
    )
    assert "apart from section 1(1), is repealed" in text
    assert ops == []
    rejection = _rejection(records, _PARTIAL_RULE)
    assert rejection["blocking"] is True
    assert "apart from section 1(1)" in rejection["extracted_text_preview"]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_1960_31_so_far_as_relating_to_cessation_stays_residual() -> None:
    """Transport (Scotland) Act 2005 s. 45 ends the Highlands and Islands
    Shipping Services Act 1960 only so far as it relates to assistance by the
    Scottish Ministers. That is not a repeal of the whole Act."""
    ops, records, text, _ = _compile_real(
        "ukpga/1960/31", "key-7c1e532445521d05857dff2f5a7cfdab"
    )
    assert "so far as relating to" in text
    assert "ceases to have effect" in text
    assert ops == []
    rejection = _rejection(records, _WHOLE_ACT_SCOPE_RULE)
    assert rejection["blocking"] is True
    assert "so far as relating to" in rejection["extracted_text_preview"]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_1949_nhs_territorial_scope_stays_residual_in_strict_mode(monkeypatch) -> None:
    """The NHS (Amendment) Act 1949 cessation extends only to England and Wales."""
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    ops, records, text, _ = _compile_real(
        "ukpga/1949/93", "key-fb551fa65da12dcdd0000b26d03c932d"
    )
    assert "spent in relation to England and Wales" in text
    assert "extends to England and Wales only" in text
    assert ops == []
    rejection = _rejection(records, _WHOLE_ACT_SCOPE_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
    assert "extends to England and Wales only" in rejection["extracted_text_preview"]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_named_whole_act_repeal_still_lowers() -> None:
    """The source names the full affected title in an unqualified repeal."""
    ops, records, text, has_table = _compile_real(
        "ukpga/1934/40", "key-f6457f6cba81c91a2b96b41a04092b84"
    )
    assert text == "19 The Administration of Justice (Appeals) Act 1934 is repealed."
    assert not has_table
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].target.special is FacetKind.WHOLE_ACT
    assert _rejection(records, _WHOLE_ACT_ADMIT_RULE)["admission_basis"] == (
        "exact_affected_title_sentence"
    )


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_named_whole_act_cessation_still_lowers() -> None:
    """A title sentence stays admitted when the feed adds a repeal status suffix."""
    ops, records, text, has_table = _compile_real(
        "ukpga/1833/99", "key-45607a916b0e13a38bcab212523c0ddf"
    )
    assert text == "1 The Fines Act 1833 ceases to have effect."
    assert not has_table
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].target.special is FacetKind.WHOLE_ACT
    assert _rejection(records, _WHOLE_ACT_ADMIT_RULE)["admission_basis"] == (
        "exact_affected_title_sentence"
    )


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_table_act_context_named_whole_act_repeal_still_lowers() -> None:
    """An exact prose clause remains admitted inside an Act with a repeal table."""
    ops, records, text, has_table = _compile_real(
        "ukpga/1998/18", "key-964f55995e96c9c4a8a5ecda781112a7"
    )
    assert text == "2 The Audit Commission Act 1998 is repealed."
    assert not has_table
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].target.special is FacetKind.WHOLE_ACT
    assert _rejection(records, _WHOLE_ACT_ADMIT_RULE)["admission_basis"] == (
        "exact_affected_title_sentence"
    )


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_repeal_table_row_without_row_binding_stays_residual() -> None:
    """A table's other rows cannot witness this effect's whole-Act scope."""
    ops, records, text, has_table = _compile_real(
        "ukpga/1803/139", "key-ebb628c82d14f526f2d0d23120744fec"
    )
    assert has_table
    assert "The whole Act." in text
    assert ops == []
    rejection = _rejection(records, _WHOLE_ACT_SCOPE_RULE)
    assert rejection["blocking"] is True
    assert rejection["strict_disposition"] == "block"
