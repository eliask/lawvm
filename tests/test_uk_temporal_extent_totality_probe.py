from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.uk_legislation.effects import UKEffectRecord, parse_effects_from_bytes
from lawvm.uk_legislation.temporal_extent_totality_probe import (
    UKTemporalExtentDisposition,
    derive_uk_temporal_extent_dispositions,
    probe_uk_temporal_extent_totality,
)
from lawvm.uk_legislation.effect_temporal import (
    UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID,
    UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID,
)
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.replay_executor import replay_uk_ops


def _effect(effect_id: str = "key-test", **kwargs: object) -> UKEffectRecord:
    values: dict[str, object] = {
        "effect_id": effect_id,
        "effect_type": "words inserted",
        "applied": True,
        "requires_applied": True,
        "modified": "2025-01-01",
        "affected_uri": "/id/ukpga/1970/9",
        "affected_class": "UnitedKingdomPublicGeneralAct",
        "affected_year": "1970",
        "affected_number": "9",
        "affected_provisions": "s. 1",
        "affecting_uri": "/id/ukpga/2020/1",
        "affecting_class": "UnitedKingdomPublicGeneralAct",
        "affecting_year": "2020",
        "affecting_number": "1",
        "affecting_provisions": "s. 2",
        "affecting_title": "",
        "in_force_dates": [{"date": "2020-01-01", "prospective": "false"}],
        "affecting_effects_extent": "E+W+S+N.I.",
    }
    values.update(kwargs)
    return UKEffectRecord(**cast(Any, values))


def test_parser_carries_effect_extent_witnesses() -> None:
    raw = b"""
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
      <entry><ukm:Effect EffectId="key-1" Type="inserted"
          Applied="true" AffectedURI="/id/ukpga/1970/9"
          AffectedClass="UnitedKingdomPublicGeneralAct" AffectedYear="1970"
          AffectedNumber="9" AffectedProvisions="s. 1"
          AffectingURI="/id/ukpga/2020/1"
          AffectingClass="UnitedKingdomPublicGeneralAct" AffectingYear="2020"
          AffectingNumber="1" AffectingProvisions="s. 2"
          AffectedExtent="E+W+S+N.I."
          AffectingEffectsExtent="E+W"
          AffectingTerritorialApplication="E">
        <ukm:InForceDates><ukm:InForce Date="2020-01-01"
          Prospective="false"/></ukm:InForceDates>
      </ukm:Effect></entry>
    </feed>
    """
    effects = parse_effects_from_bytes([raw])
    assert len(effects) == 1
    effect = effects[0]
    assert effect.affected_extent == "E+W+S+N.I."
    assert effect.affecting_effects_extent == "E+W"
    assert effect.affecting_territorial_application == "E"
    assert effect.has_extent_witness


def test_disposition_is_date_and_effect_extent_owned() -> None:
    row = derive_uk_temporal_extent_dispositions([_effect()])[0]
    assert row.temporal_status == "effective_date_owned"
    assert row.extent_status == "effect_extent_owned"
    assert row.requires_manual_resolution is False


def test_disposition_carrier_rejects_list_witness_lanes() -> None:
    row = derive_uk_temporal_extent_dispositions([_effect()])[0]
    with pytest.raises(TypeError, match="source_date_witnesses must be a tuple"):
        replace(row, source_date_witnesses=["2020-01-01"])
    with pytest.raises(TypeError, match="in_force_date_witnesses must be a tuple"):
        replace(row, in_force_date_witnesses=["2020-01-01"])


def test_disposition_carrier_rejects_unknown_status_and_bool_count() -> None:
    row = derive_uk_temporal_extent_dispositions([_effect()])[0]
    with pytest.raises(ValueError, match="unknown temporal/extent temporal_status"):
        replace(row, temporal_status="guessed_current")
    with pytest.raises(TypeError, match="date_witness_count must be an integer"):
        replace(row, date_witness_count=True)


def test_disposition_carrier_accepts_typed_residual_without_replay_authority() -> None:
    residual = UKTemporalExtentDisposition(
        effect_id="residual",
        temporal_status="source_date_missing",
        extent_status="extent_witness_missing",
        effective_date="",
        date_witness_count=0,
        effect_type="words inserted",
        affected_provisions="s. 1",
        affected_extent="",
        affecting_effects_extent="",
        affecting_territorial_application="",
        source_witness="effect_type=words inserted; affected_provisions=s. 1",
    )
    assert residual.requires_manual_resolution is True


def test_real_date_owns_mixed_feed_rows_independent_of_input_order() -> None:
    effect = _effect(
        effect_id="key-mixed-date-order",
        in_force_dates=[
            {"date": "2030-01-01", "prospective": "true"},
            {"date": "2020-01-01", "prospective": "false"},
        ],
    )
    reversed_effect = _effect(
        effect_id="key-mixed-date-order-reversed",
        in_force_dates=list(reversed(effect.in_force_dates)),
    )

    first = derive_uk_temporal_extent_dispositions([effect])[0]
    second = derive_uk_temporal_extent_dispositions([reversed_effect])[0]

    assert first.temporal_status == "effective_date_owned"
    assert first.effective_date == "2020-01-01"
    assert first.in_force_date_witnesses == ("2020-01-01", "2030-01-01")
    assert second.temporal_status == first.temporal_status
    assert second.effective_date == first.effective_date
    assert second.in_force_date_witnesses == first.in_force_date_witnesses


def test_distinct_effective_dates_remain_an_explicit_temporal_frontier() -> None:
    effect = _effect(
        effect_id="key-multiple-real-dates",
        in_force_dates=[
            {"date": "2020-01-01", "prospective": "false"},
            {"date": "2021-01-01", "prospective": "false"},
        ],
    )
    row = derive_uk_temporal_extent_dispositions([effect])[0]

    assert row.temporal_status == "source_date_ambiguous"
    assert row.effective_date == ""
    assert row.source_date_status == "multiple_nonprospective_dates"
    assert row.in_force_date_witnesses == ("2020-01-01", "2021-01-01")
    assert row.requires_manual_resolution


def test_duplicate_effective_date_is_not_a_false_temporal_conflict() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [
            _effect(
                effect_id="key-duplicate-date",
                in_force_dates=[
                    {"date": "2020-01-01", "prospective": "false"},
                    {"date": "2020-01-01", "prospective": "false"},
                ],
            )
        ]
    )[0]

    assert row.temporal_status == "effective_date_owned"
    assert row.effective_date == "2020-01-01"
    assert row.date_witness_count == 2
    assert row.requires_manual_resolution is False


def test_prospective_without_date_remains_typed_residual() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [
            _effect(
                in_force_dates=[
                    {"date": "", "prospective": "true"},
                ]
            )
        ]
    )[0]
    assert row.temporal_status == "prospective_without_date"
    assert row.requires_manual_resolution


def test_source_chain_miss_is_distinct_from_unsearched_prospective_row() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [
            _effect(
                effect_id="key-source-miss",
                in_force_dates=[{"date": "", "prospective": "true"}],
            )
        ],
        [
            {
                "effect_id": "key-source-miss",
                "rule_id": UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID,
                "source_date_status": "no_exact_restrict_start_date",
                "source_locator": "https://example.test/act/data.xml",
            }
        ],
    )[0]
    assert row.temporal_status == "source_date_missing"
    assert row.source_date_status == "no_exact_restrict_start_date"
    assert row.source_date_locator == "https://example.test/act/data.xml"
    assert row.requires_manual_resolution


def test_source_chain_multiple_dates_remain_ambiguous_in_totality_probe() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [
            _effect(
                effect_id="key-source-ambiguous",
                in_force_dates=[{"date": "", "prospective": "true"}],
            )
        ],
        [
            {
                "effect_id": "key-source-ambiguous",
                "rule_id": UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID,
                "source_dates": ("2024-06-01", "2025-06-01"),
                "source_locator": "https://example.test/act/data.xml",
            }
        ],
    )[0]

    assert row.temporal_status == "source_date_ambiguous"
    assert row.effective_date == ""
    assert row.source_date_status == (
        "multiple_exact_affecting_provision_start_dates"
    )
    assert row.source_date_witnesses == ("2024-06-01", "2025-06-01")
    assert row.source_date_locator == "https://example.test/act/data.xml"
    assert row.requires_manual_resolution


def test_never_in_force_source_note_closes_temporal_axis_without_replay_authority() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [
            _effect(
                effect_id="key-never",
                in_force_dates=[{"date": "", "prospective": "true"}],
            )
        ],
        [
            {
                "effect_id": "key-never",
                "rule_id": UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID,
            }
        ],
    )[0]
    assert row.temporal_status == "never_in_force_source_witness"
    assert row.requires_manual_resolution is False


def test_instrument_extent_witness_does_not_fill_effect_extent() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [_effect(effect_id="key-extent", affecting_effects_extent="")],
        [
            {
                "effect_id": "key-extent",
                "rule_id": UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID,
                "source_extent_witness": "E+W+S+N.I.",
                "source_locator": "https://example.test/act/data.xml",
            }
        ],
    )[0]
    assert row.extent_status == "extent_witness_missing"
    assert row.source_extent_witness == "E+W+S+N.I."
    assert row.source_extent_locator == "https://example.test/act/data.xml"


def test_extent_manual_frontier_is_bound_to_exact_effect_id() -> None:
    row = derive_uk_temporal_extent_dispositions(
        [_effect(effect_id="key-a")],
        [
            {
                "effect_id": "key-a",
                "rule_id": "uk_effect_territorial_extent_with_modifications_rejected",
            }
        ],
    )[0]
    assert row.extent_status == "extent_variant_manual_frontier"
    assert row.refinement_rule_id == (
        "uk_effect_territorial_extent_with_modifications_rejected"
    )


def test_devolved_scoped_section_is_not_whole_act_extent_guard() -> None:
    effect = _effect(
        effect_id="key-devolved-section",
        affecting_uri="/id/nisr/2022/169",
        affecting_class="NorthernIrelandStatutoryRule",
        affecting_year="2022",
        affecting_number="169",
        affected_provisions="s. 12",
    )
    row = derive_uk_temporal_extent_dispositions([effect])[0]
    assert row.extent_status == "effect_extent_owned"


def test_probe_is_default_off_and_observation_only(monkeypatch) -> None:
    effect = _effect(effect_id="key-probe")
    adjudications = []
    assert probe_uk_temporal_extent_totality(
        [effect],
        adjudications_out=adjudications,
        source_statute="ukpga/1970/9",
    ) == ()
    assert adjudications == []

    monkeypatch.setenv("LAWVM_UK_TEMPORAL_EXTENT_TOTALITY_PROBE", "1")
    adjudications = []
    dispositions = probe_uk_temporal_extent_totality(
        [
            _effect(
                effect_id="key-probe-residual",
                in_force_dates=[{"date": "", "prospective": "true"}],
            )
        ],
        adjudications_out=adjudications,
        source_statute="ukpga/1970/9",
    )
    assert len(dispositions) == 1
    assert len(adjudications) == 2
    assert all(row.blocking is False for row in adjudications)
    assert adjudications[0].detail["effect_count"] == 1
    assert adjudications[1].detail["temporal_status"] == "prospective_without_date"


def test_probe_is_reachable_from_production_replay_fold(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_GUARD_LIVENESS", "1")
    monkeypatch.setenv("LAWVM_UK_TEMPORAL_EXTENT_TOTALITY_PROBE", "1")
    base = IRStatute(
        statute_id="uk_probe/1",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=()),),
        ),
        supplements=(),
    )
    adjudications = []
    replay_uk_ops(
        base,
        [],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
        effect_records=[_effect()],
    )
    assert any(
        row.kind == "uk_replay_temporal_extent_totality_observed"
        for row in adjudications
    )


def test_source_chain_ambiguity_reaches_production_replay_fold(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_GUARD_LIVENESS", "1")
    monkeypatch.setenv("LAWVM_UK_TEMPORAL_EXTENT_TOTALITY_PROBE", "1")
    base = IRStatute(
        statute_id="uk_probe/ambiguous-source-date",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=()),),
        ),
        supplements=(),
    )
    adjudications = []
    replay_uk_ops(
        base,
        [],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
        effect_records=[
            _effect(
                effect_id="key-production-source-ambiguous",
                in_force_dates=[{"date": "", "prospective": "true"}],
            )
        ],
        effect_diagnostics=[
            {
                "effect_id": "key-production-source-ambiguous",
                "rule_id": UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID,
                "source_dates": ("2024-06-01", "2025-06-01"),
                "source_locator": "https://example.test/act/data.xml",
            }
        ],
    )
    residuals = [
        row
        for row in adjudications
        if row.kind == "uk_replay_temporal_extent_totality_observed"
        and row.op_id == "key-production-source-ambiguous"
    ]
    assert len(residuals) == 1
    assert residuals[0].detail["temporal_status"] == "source_date_ambiguous"
    assert residuals[0].detail["source_date_witnesses"] == (
        "2024-06-01",
        "2025-06-01",
    )
