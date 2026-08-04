"""The UK repeal-table matcher must not invent affected-act slugs."""

from __future__ import annotations

from lxml import etree as ET

from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.table_sources import (
    _uk_repeal_table_enactment_match_basis,
)


def _effect(
    *,
    affected_class: str = "UnitedKingdomPublicGeneralAct",
    affected_uri: str = "",
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk-table-affected-class-test",
        effect_type="repealed in part",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri=affected_uri,
        affected_class=affected_class,
        affected_year="2016",
        affected_number="10",
        affected_provisions="s. 1",
        affecting_uri="/id/ukpga/2020/5",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="5",
        affecting_provisions="Sch. 1",
        affecting_title="Test Act 2020",
        affected_title="Northern Ireland Act 2016",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )


def test_unmapped_affected_class_with_no_uri_withholds_guessed_citation_slug() -> None:
    effect = _effect(affected_class="NorthernIrelandAct")

    assert (
        _uk_repeal_table_enactment_match_basis(
            "2016 northernirelandact 10", effect
        )
        == ""
    )


def test_affected_uri_owns_slug_even_when_class_is_unmapped() -> None:
    effect = _effect(
        affected_class="NorthernIrelandAct",
        affected_uri="https://www.legislation.gov.uk/id/nia/2016/10",
    )

    assert (
        _uk_repeal_table_enactment_match_basis("2016 nia 10", effect)
        == "explicit_short_citation"
    )


def test_relative_affected_uri_owns_slug_even_when_class_is_unmapped() -> None:
    effect = _effect(
        affected_class="NorthernIrelandAct",
        affected_uri="/id/nia/2016/10",
    )

    assert (
        _uk_repeal_table_enactment_match_basis("2016 nia 10", effect)
        == "explicit_short_citation"
    )


def test_repeal_table_compile_emits_unmapped_class_observation() -> None:
    effect = _effect(affected_class="NorthernIrelandAct")
    extracted = ET.fromstring(
        "<Schedule><Number>1</Number><Title>Repeals</Title>"
        "<Text>2016 northernirelandact 10</Text></Schedule>"
    )
    diagnostics: list[dict[str, object]] = []

    compile_effect_to_ir_ops(
        effect,
        extracted,
        sequence=0,
        lowering_rejections_out=diagnostics,
    )

    observation = next(
        row
        for row in diagnostics
        if row.get("rule_id") == "uk_effect_repeal_table_affected_class_unmapped"
    )
    assert observation["blocking"] is False
    assert observation["reason_code"] == "affected_class_slug_unresolved"
    assert observation["affected_class"] == "NorthernIrelandAct"
    assert observation["affected_year"] == "2016"
    assert observation["affected_number"] == "10"
    assert "add an entry" in str(observation["hint"])
