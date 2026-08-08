"""Source-owned UK savings-qualified repeal admission regressions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lxml import etree as ET
import pytest

from farchive import Farchive

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.savings_repeal_lowering import (
    UK_SAVINGS_REPEAL_ADMITTED_RULE_ID,
    validate_source_owned_savings_repeal,
)
from lawvm.uk_legislation.source_context import evict_source_root_caches


_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive"
_SCHEDULE_REF = {
    "ref": "schedule-36",
    "uri": "https://www.legislation.gov.uk/id/ukpga/2008/9/schedule/36",
    "text": "Sch. 36",
}


def _effect(*, effect_id: str = "uk-savings-repeal-test") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="omitted",
        applied=True,
        requires_applied=False,
        modified="2009-04-01",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 19A",
        affecting_uri="/id/ukpga/2008/9",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2008",
        affecting_number="9",
        affecting_provisions="Sch. 36 para. 66",
        affecting_title="Finance Act 2008",
        in_force_dates=[{"date": "2009-04-01", "applied": "true", "prospective": "false"}],
        savings_references=[dict(_SCHEDULE_REF)],
    )


def _source() -> ET._Element:
    return ET.fromstring(
        '<P1 xmlns="http://www.legislation.gov.uk/namespaces/legislation">'
        "66 Omit section 19A (power to call for documents for purposes of enquiries)."
        "</P1>"
    )


def _rule_ids(rows: list[dict[str, Any]]) -> set[str]:
    return {str(row.get("rule_id") or "") for row in rows}


def test_source_owned_savings_omission_admits_only_typed_repeal() -> None:
    diagnostics: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source(),
        lowering_rejections_out=diagnostics,
    )

    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].payload is None
    assert ops[0].source is not None
    assert ops[0].source.statute_id == "ukpga/2008/9"
    assert UK_SAVINGS_REPEAL_ADMITTED_RULE_ID in _rule_ids(diagnostics)
    admitted = next(
        row for row in diagnostics if row.get("rule_id") == UK_SAVINGS_REPEAL_ADMITTED_RULE_ID
    )
    assert admitted["savings_references"] == [_SCHEDULE_REF]
    assert admitted["operation_kinds"] == ("repeal",)
    assert admitted["strict_disposition"] == "proceed"
    assert admitted["quirks_disposition"] == "apply"
    assert all(
        row.get("rule_id") != "uk_effect_savings_references_qualified_repeal_blocked"
        for row in diagnostics
    )


def test_source_owned_savings_omission_remains_explicit_in_strict_profile(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    diagnostics: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(effect_id="uk-savings-repeal-strict-test"),
        _source(),
        lowering_rejections_out=diagnostics,
    )
    assert len(ops) == 1
    admitted = next(
        row for row in diagnostics if row.get("rule_id") == UK_SAVINGS_REPEAL_ADMITTED_RULE_ID
    )
    assert admitted["strict_disposition"] == "proceed"
    assert admitted["quirks_disposition"] == "apply"


def test_source_owned_savings_admission_rejects_widening_operation() -> None:
    source = OperationSource(
        statute_id="ukpga/2008/9",
        title="Finance Act 2008",
        effective="2009-04-01",
    )
    widening = LegalOperation(
        op_id="widening",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "19A"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="19A", text="replacement"),
        source=source,
    )
    result = validate_source_owned_savings_repeal(
        _effect(),
        [widening],
        extracted_el=_source(),
        extracted_text="66 Omit section 19A.",
    )
    assert result.applicable is True
    assert result.admitted is False
    assert result.reason_code == "replacement_payload_or_widening_carrier_present"


def test_source_owned_savings_admission_rejects_schedule_structural_repeal() -> None:
    source = OperationSource(
        statute_id="ukpga/2008/9",
        title="Finance Act 2008",
        effective="2009-04-01",
    )
    schedule_repeal = LegalOperation(
        op_id="schedule-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "2"),),
            root="supplements",
        ),
        source=source,
    )
    result = validate_source_owned_savings_repeal(
        _effect(),
        [schedule_repeal],
        extracted_el=_source(),
        extracted_text="66 Omit schedule 2.",
    )
    assert result.applicable is True
    assert result.admitted is False
    assert result.reason_code == "schedule_structural_repeal_requires_savings_scope"


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2008_9_savings_omission_is_source_owned() -> None:
    effect_id = "key-4b5f0893f0e1c7f20fa2665fc3d5de94"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == effect_id
        )
        diagnostics: list[dict[str, Any]] = []
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=diagnostics,
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=diagnostics,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
        assert len(ops) == 1
        assert ops[0].action is StructuralAction.REPEAL
        assert UK_SAVINGS_REPEAL_ADMITTED_RULE_ID in _rule_ids(diagnostics)
        assert not any(
            row.get("rule_id") == "uk_effect_savings_references_qualified_repeal_blocked"
            for row in diagnostics
        )


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2012_schedule_savings_repeals_remain_withheld() -> None:
    """The real repeal-table schedule rows must not erase saved schedules."""

    effect_ids = {
        "key-4dbc6a4d297f7b922871945f45fb22d2",  # Medicines Act Sch. 2
        "key-9847997e10d08115ac09f9477d71ed9f",  # Medicines Act Sch. 1A
    }
    with Farchive(_DB_PATH, readonly=True) as archive:
        rows = load_effects_for_statute_from_archive("ukpga/1968/67", archive)
        selected = [row for row in rows if row.effect_id in effect_ids]
        assert {row.effect_id for row in selected} == effect_ids
        for effect in selected:
            diagnostics: list[dict[str, Any]] = []
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=diagnostics,
            )
            try:
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    payload_extracted_el=selection.payload_element,
                    source_root=selection.source_context.root,
                    source_authority_layer=selection.source_context.authority_layer,
                    lowering_rejections_out=diagnostics,
                )
            finally:
                evict_source_root_caches(selection.source_context.root)
            assert ops == []
            blocked = [
                row
                for row in diagnostics
                if row.get("rule_id")
                == "uk_effect_savings_references_qualified_repeal_blocked"
            ]
            assert len(blocked) == 1
            assert (
                blocked[0].get("source_owned_admission_reason_code")
                == "schedule_structural_repeal_requires_savings_scope"
            )
