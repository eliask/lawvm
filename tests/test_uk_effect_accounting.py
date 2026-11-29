import dataclasses

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.uk_legislation.effect_accounting import (
    build_uk_effect_accounting,
    route_uk_effect_diagnostics,
)
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.ordering import _order_uk_effects_for_replay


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
        diagnostics=(
            {
                "effect_id": "effect-2",
                "rule_id": "uk_effect_manual_frontier",
                "blocking": True,
            },
        ),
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


def test_ordering_group_observation_is_routed_out_of_member_ledger() -> None:
    later_citation = dataclasses.replace(_effect("effect-z"), affecting_provisions="s. 22(2)(a)")
    earlier_citation = dataclasses.replace(_effect("effect-a"), affecting_provisions="s. 10(3)(b)")
    ordering_diagnostics: list[dict[str, object]] = []
    ordered = _order_uk_effects_for_replay(
        (later_citation, earlier_citation),
        effective_date_overrides={
            "effect-z": "2026-04-29",
            "effect-a": "2026-04-29",
        },
        diagnostics_out=ordering_diagnostics,
    )

    routed = route_uk_effect_diagnostics(ordering_diagnostics)
    assert [effect.effect_id for effect in ordered] == ["effect-a", "effect-z"]
    assert routed.effect_diagnostics == ()
    assert len(routed.group_observations) == 1
    finding = routed.group_observations[0]
    assert finding["rule_id"] == "uk_effect_source_provision_order_normalized"
    assert finding["effective_date"] == "2026-04-29"
    assert finding["affected_target"] == "s. 1"
    assert finding["affecting_act_id"] == "ukpga/2020/1"
    assert finding["original_effect_ids"] == ("effect-z", "effect-a")
    assert finding["ordered_effect_ids"] == ("effect-a", "effect-z")
    assert finding["original_affecting_provisions"] == ("s. 22(2)(a)", "s. 10(3)(b)")
    assert finding["ordered_affecting_provisions"] == ("s. 10(3)(b)", "s. 22(2)(a)")

    accounting = build_uk_effect_accounting(
        unit_id="ukpga/2000/1",
        effects=ordered,
        ops=(),
        diagnostics=routed.effect_diagnostics,
        group_observations=routed.group_observations,
    )
    assert not accounting.clean
    assert accounting.ledger.source_effect_ids == ("effect-a", "effect-z")
    assert tuple(receipt.effect_id for receipt in accounting.ledger.receipts) == (
        "effect-a",
        "effect-z",
    )
    assert accounting.group_observations == routed.group_observations


@pytest.mark.parametrize(
    ("diagnostic", "expected_id"),
    [
        ({"rule_id": "uk_effect_scope_test", "effect_id": "bogus", "blocking": False}, "uk-diagnostic-unmatched:0"),
        ({"rule_id": "uk_effect_scope_test", "blocking": False}, "uk-diagnostic-unmatched:0"),
        ({"rule_id": "uk_effect_scope_test", "effect_id": "bogus", "blocking": True}, "uk-diagnostic-unmatched:0"),
        ({"rule_id": "uk_effect_scope_test", "blocking": True}, "uk-diagnostic-unmatched:0"),
    ],
)
def test_routed_effect_diagnostic_with_missing_or_bogus_id_is_refused(
    diagnostic: dict[str, object], expected_id: str
) -> None:
    group = {
        "rule_id": "uk_effect_source_provision_order_normalized",
        "original_effect_ids": ("effect-1", "effect-2"),
        "ordered_effect_ids": ("effect-2", "effect-1"),
    }
    routed = route_uk_effect_diagnostics((group, diagnostic))
    assert routed.group_observations == (group,)
    assert routed.effect_diagnostics == (diagnostic,)

    accounting = build_uk_effect_accounting(
        unit_id="ukpga/2000/1",
        effects=(_effect("effect-1"), _effect("effect-2")),
        ops=(),
        diagnostics=routed.effect_diagnostics,
        group_observations=routed.group_observations,
    )
    assert not accounting.clean
    assert f"uk_effect_accounting_unmatched_diagnostic:{expected_id}" in accounting.violations
