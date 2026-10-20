"""Focused UK effect_temporal typed-until-nest pins."""

from lawvm.core.temporal_resolution import (
    TEMPORAL_SOURCE_BACKED_OVERRIDE,
    TemporalResolutionEvidence,
)
from lawvm.uk_legislation.effect_temporal import (
    UKCommencementMetadata,
    UKCommencementMetadataStatus,
    _commencement_override_temporal_evidence,
)
from lawvm.uk_legislation.effects import UKEffectRecord


def test_uk_commencement_override_temporal_evidence_stays_typed_until_nest() -> None:
    effect = UKEffectRecord(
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
    )
    metadata = UKCommencementMetadata(
        effective_date="2020-04-01",
        source_locator="uksi/2020/1",
        commencement_status=UKCommencementMetadataStatus.SINGLE_DATE,
        dates=("2020-04-01",),
        made_dates=(),
    )

    typed = _commencement_override_temporal_evidence(effect=effect, metadata=metadata)
    assert type(typed) is TemporalResolutionEvidence

    expected_wire = typed.to_diagnostic_detail()
    diagnostics_out: list[dict[str, object]] = []
    diagnostics_out.append(expected_wire)
    assert diagnostics_out[0] == expected_wire
    assert diagnostics_out[0]["temporal_resolution_status"] == TEMPORAL_SOURCE_BACKED_OVERRIDE
    assert diagnostics_out[0]["effective_date"] == "2020-04-01"
    assert diagnostics_out[0]["effect_id"] == "uk_test_effect"
