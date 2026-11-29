"""A quoted-word omission is not a schedule-entry repeal.

Replay deletes a schedule entry whose text equals or starts with the repeal
anchor. When the clause's operands are quoted words, that prefix match would
repeal the whole entry. Lowering blocks instead.
"""

from typing import Any

import pytest
from lxml import etree as ET

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import LegalAddress, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_RULE_ID = "uk_effect_schedule_list_entry_quoted_word_omission_rejected"


def _effect(effect_type: str, provisions: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_schedule_quoted_word_omission",
        effect_type=effect_type,
        applied=True,
        requires_applied=True,
        modified="2010-07-01",
        affected_uri="/id/ukpga/2007/3/schedule/4",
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


def _compile(xml: str, effect_type: str, provisions: str = "Sch. 4") -> tuple[list[Any], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(effect_type, provisions),
        ET.fromstring(xml.format(ns=_LEG_NS)),
        sequence=0,
        lowering_rejections_out=records,
    )
    return ops, records


def _blocking(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record.get("blocking") is True]


def test_quoted_word_omission_does_not_repeal_schedule_entry() -> None:
    ops, records = _compile(
        '<P3 xmlns="{ns}"><Text>omit “alpha”.</Text></P3>',
        "words omitted",
    )

    assert ops == []
    blocking = _blocking(records)
    assert [record["rule_id"] for record in blocking] == [_RULE_ID]
    record = blocking[0]
    assert record["reason_code"] == "quoted_word_omission_is_not_schedule_entry_repeal"
    assert record["strict_disposition"] == "block"
    assert record["operands"] == ["alpha"]
    assert "omit" in record["extracted_text_preview"]
    assert "alpha" in record["extracted_text_preview"]


def test_unquoted_entry_repeal_still_repeals_the_entry() -> None:
    ops, records = _compile(
        '<P3 xmlns="{ns}"><Text>the entry relating to the Scottish Arts Council is repealed.</Text></P3>',
        "entry repealed",
        provisions="Sch. 3",
    )

    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].witness_rule_id == "uk_effect_schedule_list_entry_repeal"
    assert ops[0].target == LegalAddress(path=(("schedule", "3"),), root="supplements")
    assert _blocking(records) == []


_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
@pytest.mark.parametrize(
    ("statute_id", "effect_id", "operand"),
    (
        # Finance Act 2007 Sch. 4: 'in the entry for “distribution (except in
        # Chapter 4 of Part 11)”, omit “(except in Chapter 4 of Part 11)”.'
        (
            "ukpga/2007/3",
            "key-ee98901418cba638a3840188db4a07b3",
            "(except in Chapter 4 of Part 11)",
        ),
        # eur/2019/125 Annex 8: 'in the section of the table concerning box 5
        # of the form, omit “third”.'
        ("eur/2019/125", "key-9ccb0e8625e60d74cae3741d867135db", "third"),
    ),
)
def test_real_quoted_word_omission_does_not_repeal_schedule_entry(
    statute_id: str, effect_id: str, operand: str
) -> None:
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive(statute_id, archive)
        }
        effect = effects[effect_id]
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            records: list[dict[str, Any]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=records,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert ops == []
    assert not any(op.action is StructuralAction.REPEAL for op in ops)
    blocking = _blocking(records)
    assert [record["rule_id"] for record in blocking] == [_RULE_ID]
    assert blocking[0]["strict_disposition"] == "block"
    assert operand in blocking[0]["extracted_text_preview"]
    assert operand in blocking[0]["operands"]
