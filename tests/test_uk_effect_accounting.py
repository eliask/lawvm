from __future__ import annotations

import dataclasses

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.uk_legislation.effect_accounting import (
    build_uk_effect_accounting,
)
from lawvm.uk_legislation.effects import UKEffectRecord


def _effect(effect_id: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions="s. 1",
        affecting_uri="",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Amending Act",
    )


def _op(op_id: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
    )


def test_uk_effect_accounting_partitions_emitted_and_typed_residual() -> None:
    accounting = build_uk_effect_accounting(
        unit_id="ukpga/2000/1",
        effects=(_effect("effect-1"), _effect("effect-2")),
        ops=(_op("effect-1"),),
        diagnostics=({
            "effect_id": "effect-2",
            "rule_id": "uk_effect_manual_frontier",
            "blocking": True,
        },),
    )

    assert accounting.clean
    assert accounting.emitted_op_count == 1
    assert accounting.disposition_counts() == {
        "op_emitted": 1,
        "typed_rejection": 1,
        "typed_observation": 0,
    }


def test_uk_effect_accounting_surfaces_silent_effect_and_unwarranted_op() -> None:
    accounting = build_uk_effect_accounting(
        unit_id="ukpga/2000/1",
        effects=(_effect("effect-1"),),
        ops=(_op("not-an-effect"),),
        diagnostics=(),
    )

    assert not accounting.clean
    assert any("silent_effect:effect-1" in item for item in accounting.violations)
    assert any("unwarranted_ops" in item for item in accounting.violations)


def test_uk_effect_accounting_rejects_untyped_evidence_lanes() -> None:
    accounting = build_uk_effect_accounting(
        unit_id="ukpga/2000/1",
        effects=(_effect("effect-1"),),
        ops=(),
        diagnostics=(),
    )
    with pytest.raises(TypeError, match="violations must be a tuple"):
        dataclasses.replace(accounting, violations=[])
    with pytest.raises(TypeError, match="operation_bindings must be a tuple"):
        dataclasses.replace(accounting, operation_bindings=[])
