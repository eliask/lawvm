from __future__ import annotations

from typing import Any

from lawvm.uk_legislation.effect_temporal import (
    UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_INHERITED_START_DATE_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID,
    UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID,
    UK_UNDATED_APPLIED_SI_COMMENCEMENT_DATE_RULE_ID,
    UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID,
    resolve_uk_prospective_affecting_provision_dates,
    resolve_uk_affecting_source_extent_witnesses,
    resolve_uk_effective_date_overrides_for_replay,
)
from lawvm.uk_legislation.effects import UKEffectRecord


def _undated_applied_si_effect(*, effect_id: str = "uk_test_effect") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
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
    )


class _Archive:
    def __init__(self, payload_by_locator: dict[str, bytes]) -> None:
        self._payload_by_locator = payload_by_locator

    def get(self, locator: str) -> bytes:
        return self._payload_by_locator.get(locator, b"")


def _data_locator() -> str:
    return "https://www.legislation.gov.uk/uksi/1999/416/data.xml"


def _prospective_act_effect(
    *, effect_id: str = "uk_prospective_effect", affecting_provisions: str = "s. 2"
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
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
        affecting_provisions=affecting_provisions,
        affecting_title="Test Act",
        in_force_dates=[{"date": "", "prospective": "true"}],
    )


def _act_data_locator() -> str:
    return "https://www.legislation.gov.uk/ukpga/2020/1/data.xml"


def test_si_commencement_override_records_single_metadata_date() -> None:
    archive = _Archive(
        {
            _data_locator(): b"""
            <Legislation xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
              <ukm:SecondaryMetadata>
                <ukm:ComingIntoForce>
                  <ukm:DateTime Date="1999-02-20"/>
                </ukm:ComingIntoForce>
              </ukm:SecondaryMetadata>
            </Legislation>
            """
        }
    )

    diagnostics: list[dict[str, Any]] = []
    overrides = resolve_uk_effective_date_overrides_for_replay(
        [_undated_applied_si_effect()],
        archive,
        diagnostics_out=diagnostics,
    )

    assert overrides == {"uk_test_effect": "1999-02-20"}
    assert diagnostics[0]["rule_id"] == UK_UNDATED_APPLIED_SI_COMMENCEMENT_DATE_RULE_ID
    assert diagnostics[0]["temporal_resolution_status"] == "source_backed_override"
    assert diagnostics[0]["effective_date"] == "1999-02-20"
    assert diagnostics[0]["source_locator"] == _data_locator()


def test_prospective_effect_records_exact_affecting_provision_date_chain() -> None:
    archive = _Archive(
        {
            _act_data_locator(): b"""
            <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
              <Section IdURI="http://www.legislation.gov.uk/id/ukpga/2020/1/section/2"
                       RestrictStartDate="2024-06-01"/>
            </Legislation>
            """
        }
    )
    diagnostics: list[dict[str, Any]] = []
    dated = resolve_uk_prospective_affecting_provision_dates(
        [_prospective_act_effect()], archive, diagnostics_out=diagnostics
    )
    assert dated == {"uk_prospective_effect": ("2024-06-01",)}
    assert diagnostics[0]["rule_id"] == UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_RULE_ID
    assert diagnostics[0]["effective_date"] == "2024-06-01"
    assert diagnostics[0]["authority_layer"] == "AFFECTING_PROVISION_RESTRICT_START_DATE"
    assert diagnostics[0]["replay_authorized"] is False


def test_prospective_effect_records_inherited_versioned_container_date() -> None:
    archive = _Archive(
        {
            _act_data_locator(): b"""
            <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
              <Body>
                <P1group RestrictStartDate="2024-06-01">
                  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/2020/1/section/2"/>
                </P1group>
              </Body>
            </Legislation>
            """
        }
    )
    diagnostics: list[dict[str, Any]] = []
    dated = resolve_uk_prospective_affecting_provision_dates(
        [_prospective_act_effect()], archive, diagnostics_out=diagnostics
    )
    assert dated == {"uk_prospective_effect": ("2024-06-01",)}
    assert (
        diagnostics[0]["rule_id"]
        == UK_PROSPECTIVE_AFFECTING_PROVISION_INHERITED_START_DATE_RULE_ID
    )
    assert diagnostics[0]["source_date_provenance"] == (
        "inherited_container_restrict_start_date"
    )
    assert diagnostics[0]["source_container_tags"] == ("P1group",)
    assert diagnostics[0]["replay_authorized"] is False


def test_explicit_never_in_force_feed_note_is_retained_as_non_authoritative_witness() -> None:
    effect = _prospective_act_effect()
    effect.comments = "Repealed without ever being in force"
    diagnostics: list[dict[str, Any]] = []
    resolve_uk_prospective_affecting_provision_dates(
        [effect], _Archive({}), diagnostics_out=diagnostics
    )
    assert diagnostics[0]["rule_id"] == UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID
    assert diagnostics[0]["source_note_status"] == "repealed_without_ever_being_in_force"
    assert diagnostics[0]["replay_authorized"] is False


def test_affecting_root_extent_is_recorded_without_filling_effect_scope() -> None:
    archive = _Archive(
        {
            _act_data_locator(): b"""
            <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
                         RestrictExtent="E+W+S+N.I."/>
            """
        }
    )
    effect = _prospective_act_effect()
    diagnostics: list[dict[str, Any]] = []
    witnesses = resolve_uk_affecting_source_extent_witnesses(
        [effect], archive, diagnostics_out=diagnostics
    )
    assert witnesses == {"uk_prospective_effect": "E+W+S+N.I."}
    assert diagnostics[0]["rule_id"] == UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID
    assert diagnostics[0]["source_extent_scope"] == "affecting_instrument_root"
    assert diagnostics[0]["replay_authorized"] is False


def test_prospective_effect_keeps_multiple_affecting_provision_dates_unresolved() -> None:
    archive = _Archive(
        {
            _act_data_locator(): b"""
            <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
              <Section IdURI="http://www.legislation.gov.uk/id/ukpga/2020/1/section/2"
                       RestrictStartDate="2024-06-01"/>
              <Section IdURI="http://www.legislation.gov.uk/id/ukpga/2020/1/section/3"
                       RestrictStartDate="2025-06-01"/>
            </Legislation>
            """
        }
    )
    diagnostics: list[dict[str, Any]] = []
    dated = resolve_uk_prospective_affecting_provision_dates(
        [_prospective_act_effect(affecting_provisions="s. 2 and s. 3")],
        archive,
        diagnostics_out=diagnostics,
    )
    assert dated == {"uk_prospective_effect": ("2024-06-01", "2025-06-01")}
    assert diagnostics[0]["rule_id"] == UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID
    assert "effective_date" not in diagnostics[0]


def test_prospective_effect_records_source_chain_miss_when_xml_has_no_exact_date() -> None:
    diagnostics: list[dict[str, Any]] = []
    resolve_uk_prospective_affecting_provision_dates(
        [_prospective_act_effect()],
        _Archive(
            {
                _act_data_locator(): b"""
                <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
                  <Section IdURI="http://www.legislation.gov.uk/id/ukpga/2020/1/section/99"/>
                </Legislation>
                """
            }
        ),
        diagnostics_out=diagnostics,
    )
    assert diagnostics[0]["rule_id"] == UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID
    assert diagnostics[0]["source_date_status"] == "no_exact_restrict_start_date"
    assert diagnostics[0]["source_xml_present"] is True
    assert diagnostics[0]["replay_authorized"] is False


def test_prospective_effect_records_source_chain_unavailable() -> None:
    diagnostics: list[dict[str, Any]] = []
    resolve_uk_prospective_affecting_provision_dates(
        [_prospective_act_effect()], _Archive({}), diagnostics_out=diagnostics
    )
    assert diagnostics[0]["rule_id"] == UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID
    assert diagnostics[0]["source_date_status"] == "source_xml_unavailable"
    assert diagnostics[0]["source_xml_present"] is False


def test_si_commencement_override_rejects_multi_date_metadata_with_diagnostic() -> None:
    archive = _Archive(
        {
            _data_locator(): b"""
            <Legislation xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
              <ukm:SecondaryMetadata>
                <ukm:ComingIntoForce>
                  <ukm:DateTime Date="1999-02-20"/>
                  <ukm:DateTime Date="1999-03-01"/>
                </ukm:ComingIntoForce>
              </ukm:SecondaryMetadata>
            </Legislation>
            """
        }
    )

    diagnostics: list[dict[str, Any]] = []
    overrides = resolve_uk_effective_date_overrides_for_replay(
        [_undated_applied_si_effect()],
        archive,
        diagnostics_out=diagnostics,
    )

    assert overrides == {}
    assert diagnostics == [
        {
            "rule_id": UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID,
            "family": "temporal_recovery",
            "phase": "lowering",
            "effect_id": "uk_test_effect",
            "affecting_act_id": "uksi/1999/416",
            "affected_provisions": "Sch. 6 Pt. 4",
            "affecting_provisions": "Sch. 1 para. 18(2)",
            "effect_type": "words substituted",
            "commencement_metadata_status": "multiple_or_textual",
            "commencement_metadata_dates": ("1999-02-20", "1999-03-01"),
            "commencement_metadata_made_dates": (),
            "commencement_default_candidate": False,
            "source_locator": _data_locator(),
            "authority_layer": "AFFECTING_ACT_METADATA",
            "temporal_resolution_status": "unknown_effective_date",
            "reason": (
                "UK effect feed marked this statutory-instrument effect as applied "
                "but omitted an effect-level in-force date; LawVM did not use an SI "
                "commencement fallback because the affecting instrument metadata "
                "does not expose exactly one commencement date."
            ),
            "blocking": False,
            "strict_disposition": "record",
            "quirks_disposition": "record",
        }
    ]


def test_si_commencement_override_rejects_missing_metadata_source_with_diagnostic() -> None:
    diagnostics: list[dict[str, Any]] = []
    overrides = resolve_uk_effective_date_overrides_for_replay(
        [_undated_applied_si_effect()],
        _Archive({}),
        diagnostics_out=diagnostics,
    )

    assert overrides == {}
    assert diagnostics[0]["rule_id"] == UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID
    assert diagnostics[0]["temporal_resolution_status"] == "unknown_effective_date"
    assert diagnostics[0]["commencement_metadata_status"] == "source_xml_unavailable"
    assert diagnostics[0]["commencement_metadata_dates"] == ()
    assert diagnostics[0]["commencement_metadata_made_dates"] == ()
    assert diagnostics[0]["commencement_default_candidate"] is False
    assert "source_locator" not in diagnostics[0]
    assert "authority_layer" not in diagnostics[0]


def test_si_commencement_override_rejects_textual_metadata_with_diagnostic() -> None:
    archive = _Archive(
        {
            _data_locator(): b"""
            <Legislation xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
              <ukm:SecondaryMetadata>
                <ukm:ComingIntoForce>
                  <ukm:Text>Coming into force in accordance with article 1</ukm:Text>
                </ukm:ComingIntoForce>
              </ukm:SecondaryMetadata>
            </Legislation>
            """
        }
    )

    diagnostics: list[dict[str, Any]] = []
    overrides = resolve_uk_effective_date_overrides_for_replay(
        [_undated_applied_si_effect()],
        archive,
        diagnostics_out=diagnostics,
    )

    assert overrides == {}
    assert diagnostics[0]["rule_id"] == UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID
    assert diagnostics[0]["commencement_metadata_status"] == "textual_or_missing_date"
    assert diagnostics[0]["commencement_metadata_dates"] == ()
    assert diagnostics[0]["commencement_metadata_made_dates"] == ()
    assert diagnostics[0]["commencement_default_candidate"] is False


def test_si_commencement_override_records_made_date_default_candidate_without_override() -> None:
    archive = _Archive(
        {
            _data_locator(): b"""
            <Legislation xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
              <ukm:SecondaryMetadata>
                <ukm:Made Date="1999-02-19"/>
              </ukm:SecondaryMetadata>
            </Legislation>
            """
        }
    )

    diagnostics: list[dict[str, Any]] = []
    overrides = resolve_uk_effective_date_overrides_for_replay(
        [_undated_applied_si_effect()],
        archive,
        diagnostics_out=diagnostics,
    )

    assert overrides == {}
    assert diagnostics[0]["rule_id"] == UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID
    assert diagnostics[0]["commencement_metadata_status"] == (
        "default_commencement_made_date_candidate"
    )
    assert diagnostics[0]["commencement_metadata_dates"] == ()
    assert diagnostics[0]["commencement_metadata_made_dates"] == ("1999-02-19",)
    assert diagnostics[0]["commencement_default_candidate"] is True


def test_si_commencement_override_rejects_unparsable_source_with_diagnostic() -> None:
    diagnostics: list[dict[str, Any]] = []
    overrides = resolve_uk_effective_date_overrides_for_replay(
        [_undated_applied_si_effect()],
        _Archive({_data_locator(): b"<Legislation>"}),
        diagnostics_out=diagnostics,
    )

    assert overrides == {}
    assert diagnostics[0]["rule_id"] == UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID
    assert diagnostics[0]["commencement_metadata_status"] == "source_xml_parse_error"
    assert diagnostics[0]["commencement_metadata_dates"] == ()
    assert diagnostics[0]["commencement_metadata_made_dates"] == ()
    assert diagnostics[0]["commencement_default_candidate"] is False
    assert diagnostics[0]["source_locator"] == _data_locator()
    assert diagnostics[0]["authority_layer"] == "AFFECTING_ACT_METADATA"
    assert diagnostics[0]["parse_error"]
