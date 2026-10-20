"""Focused UK effect_temporal typed-until-nest pins."""

from dataclasses import replace

from lawvm.core.temporal_resolution import (
    TEMPORAL_SOURCE_BACKED_OVERRIDE,
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TemporalResolutionEvidence,
)
from lawvm.uk_legislation.affecting_act_commencement import START_DATE_PROVENANCE_INHERITED
from lawvm.uk_legislation.effect_temporal import (
    UKCommencementMetadata,
    UKCommencementMetadataStatus,
    UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID,
    UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID,
    _append_commencement_override_observation,
    _append_commencement_unresolved_observation,
    _append_never_in_force_source_note,
    _append_prospective_provision_date_ambiguity,
    _append_prospective_provision_date_missing,
    _append_prospective_provision_date_observation,
    _append_prospective_provision_inherited_date_observation,
    _commencement_override_temporal_evidence,
    _commencement_unresolved_temporal_evidence,
    _never_in_force_source_note_temporal_evidence,
    _prospective_provision_date_ambiguity_temporal_evidence,
    _prospective_provision_date_missing_temporal_evidence,
    _prospective_provision_date_temporal_evidence,
    _prospective_provision_inherited_date_temporal_evidence,
)
from lawvm.uk_legislation.effects import UKEffectRecord


def _undated_applied_si_effect(*, comments: str = "") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_effect",
        effect_type="words substituted",
        applied=True,
        requires_applied=False,
        modified="2016-06-02",
        affected_uri="/id/ukpga/1996/61",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1996",
        affected_number="61",
        affected_provisions="Sch. 6 Pt. 4",
        affecting_uri="/id/uksi/1999/416",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="1999",
        affecting_number="416",
        affecting_provisions="Sch. 1 para. 18(2)",
        affecting_title="Test Order",
        in_force_dates=[],
        comments=comments,
    )


def _prospective_act_effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_prospective_effect",
        effect_type="words inserted",
        applied=False,
        requires_applied=True,
        modified="2026-01-01",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 1",
        affecting_uri="/id/ukpga/2020/1",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 2",
        affecting_title="Test Act",
        in_force_dates=[{"date": "", "prospective": "true"}],
    )


def _assert_typed_nest_matches_append(
    typed: TemporalResolutionEvidence,
    diagnostics_out: list[dict[str, object]],
) -> dict[str, object]:
    assert type(typed) is TemporalResolutionEvidence
    expected_wire = typed.to_diagnostic_detail()
    assert diagnostics_out[0] == expected_wire
    return expected_wire


def test_uk_commencement_override_temporal_evidence_stays_typed_until_nest() -> None:
    effect = _undated_applied_si_effect()
    metadata = UKCommencementMetadata(
        effective_date="2020-04-01",
        source_locator="uksi/2020/1",
        commencement_status=UKCommencementMetadataStatus.SINGLE_DATE,
        dates=("2020-04-01",),
        made_dates=(),
    )

    typed = _commencement_override_temporal_evidence(effect=effect, metadata=metadata)
    diagnostics_out: list[dict[str, object]] = []
    _append_commencement_override_observation(
        diagnostics_out, effect=effect, metadata=metadata
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["temporal_resolution_status"] == TEMPORAL_SOURCE_BACKED_OVERRIDE
    assert wire["effective_date"] == "2020-04-01"
    assert wire["effect_id"] == "uk_test_effect"


def test_uk_commencement_unresolved_temporal_evidence_stays_typed_until_nest() -> None:
    effect = _undated_applied_si_effect()
    metadata = UKCommencementMetadata(
        effective_date="",
        source_locator="uksi/2020/1",
        commencement_status=UKCommencementMetadataStatus.MULTIPLE_OR_TEXTUAL,
        dates=("2020-04-01", "2020-05-01"),
        made_dates=("2019-12-01",),
        parse_error="",
    )

    typed = _commencement_unresolved_temporal_evidence(effect=effect, metadata=metadata)
    diagnostics_out: list[dict[str, object]] = []
    _append_commencement_unresolved_observation(
        diagnostics_out, effect=effect, metadata=metadata
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["rule_id"] == UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID
    assert wire["temporal_resolution_status"] == TEMPORAL_UNKNOWN_EFFECTIVE_DATE
    assert wire["commencement_metadata_status"] == "multiple_or_textual"
    assert "effective_date" not in wire


def test_uk_prospective_provision_date_temporal_evidence_stays_typed_until_nest() -> None:
    effect = _prospective_act_effect()
    source_locator = "ukpga/2020/1"
    unique_dates = ("2024-06-01",)

    typed = _prospective_provision_date_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        unique_dates=unique_dates,
    )
    diagnostics_out: list[dict[str, object]] = []
    _append_prospective_provision_date_observation(
        diagnostics_out,
        effect=effect,
        source_locator=source_locator,
        start_dates=unique_dates,
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["temporal_resolution_status"] == TEMPORAL_SOURCE_BACKED_OVERRIDE
    assert wire["effective_date"] == "2024-06-01"
    assert wire["source_date_kind"] == "exact_affecting_provision_start_date"
    assert wire["replay_authorized"] is False


def test_uk_prospective_provision_inherited_date_temporal_evidence_stays_typed_until_nest() -> (
    None
):
    effect = _prospective_act_effect()
    source_locator = "ukpga/2020/1"
    unique_dates = ("2024-06-01",)
    source_tags = ("P1group",)

    typed = _prospective_provision_inherited_date_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        unique_dates=unique_dates,
        source_tags=source_tags,
    )
    diagnostics_out: list[dict[str, object]] = []
    _append_prospective_provision_inherited_date_observation(
        diagnostics_out,
        effect=effect,
        source_locator=source_locator,
        start_dates=unique_dates,
        source_tags=source_tags,
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["temporal_resolution_status"] == TEMPORAL_SOURCE_BACKED_OVERRIDE
    assert wire["source_date_provenance"] == START_DATE_PROVENANCE_INHERITED
    assert wire["source_container_tags"] == ("P1group",)


def test_uk_prospective_provision_date_ambiguity_temporal_evidence_stays_typed_until_nest() -> (
    None
):
    effect = _prospective_act_effect()
    source_locator = "ukpga/2020/1"
    unique_dates = ("2024-06-01", "2025-06-01")

    typed = _prospective_provision_date_ambiguity_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        unique_dates=unique_dates,
    )
    diagnostics_out: list[dict[str, object]] = []
    _append_prospective_provision_date_ambiguity(
        diagnostics_out,
        effect=effect,
        source_locator=source_locator,
        start_dates=unique_dates,
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["temporal_resolution_status"] == TEMPORAL_UNKNOWN_EFFECTIVE_DATE
    assert wire["source_date_kind"] == "multiple_exact_affecting_provision_start_dates"
    assert "effective_date" not in wire


def test_uk_prospective_provision_date_missing_temporal_evidence_stays_typed_until_nest() -> (
    None
):
    effect = _prospective_act_effect()
    source_locator = "ukpga/2020/1"

    typed = _prospective_provision_date_missing_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        source_date_status="no_exact_restrict_start_date",
    )
    diagnostics_out: list[dict[str, object]] = []
    _append_prospective_provision_date_missing(
        diagnostics_out,
        effect=effect,
        source_locator=source_locator,
        source_date_status="no_exact_restrict_start_date",
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["rule_id"] == UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID
    assert wire["source_xml_present"] is True


def test_uk_prospective_provision_source_unavailable_temporal_evidence_stays_typed_until_nest() -> (
    None
):
    effect = _prospective_act_effect()
    source_locator = "ukpga/2020/1"

    typed = _prospective_provision_date_missing_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        source_date_status="source_xml_unavailable",
    )
    diagnostics_out: list[dict[str, object]] = []
    _append_prospective_provision_date_missing(
        diagnostics_out,
        effect=effect,
        source_locator=source_locator,
        source_date_status="source_xml_unavailable",
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["rule_id"] == UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID
    assert wire["source_xml_present"] is False


def test_uk_never_in_force_source_note_temporal_evidence_stays_typed_until_nest() -> None:
    effect = replace(
        _prospective_act_effect(),
        comments="Repealed without ever being in force",
    )
    note_status = "repealed_without_ever_being_in_force"

    typed = _never_in_force_source_note_temporal_evidence(
        effect=effect,
        note_status=note_status,
    )
    diagnostics_out: list[dict[str, object]] = []
    _append_never_in_force_source_note(
        diagnostics_out,
        effect=effect,
        note_status=note_status,
    )
    wire = _assert_typed_nest_matches_append(typed, diagnostics_out)
    assert wire["temporal_resolution_status"] == TEMPORAL_UNKNOWN_EFFECTIVE_DATE
    assert wire["source_note_status"] == note_status
    assert wire["replay_authorized"] is False
