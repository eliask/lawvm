from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
    UKCoordinateDimension,
    UKCoordinateDimensionName,
    UKCoordinateDimensionStatus,
    UKEffectCheckpoint,
    UKEffectCheckpointKind,
    UKEffectCoordinateDisposition,
    UKEffectDimensionEvidence,
    UKEffectTerminal,
    UKKeeperManifestation,
    UKKeeperManifestationKind,
    UKLegalStateCoordinate,
    compare_uk_state_coordinates,
    derive_uk_effect_coordinate_dispositions,
)
from lawvm.uk_legislation.temporal_extent_totality_probe import (
    derive_uk_temporal_extent_dispositions,
)


def _dimension(
    name: UKCoordinateDimensionName,
    value: str,
) -> UKCoordinateDimension:
    return UKCoordinateDimension(
        name=name,
        status=UKCoordinateDimensionStatus.RESOLVED,
        value=value,
        evidence_refs=(f"test:{name.value}",),
    )


def _coordinate(*, legal_as_of: str = "2026-01-01", extent: str = "E+W") -> UKLegalStateCoordinate:
    return UKLegalStateCoordinate(
        statute_id="ukpga/2020/17",
        legal_as_of=_dimension(UKCoordinateDimensionName.LEGAL_AS_OF, legal_as_of),
        extent=_dimension(UKCoordinateDimensionName.EXTENT, extent),
        application=UKCoordinateDimension(
            name=UKCoordinateDimensionName.APPLICATION,
            status=UKCoordinateDimensionStatus.NOT_APPLICABLE,
            evidence_refs=("test:application",),
        ),
        purpose=UKCoordinateDimension(
            name=UKCoordinateDimensionName.PURPOSE,
            status=UKCoordinateDimensionStatus.NOT_APPLICABLE,
            evidence_refs=("test:purpose",),
        ),
        savings=UKCoordinateDimension(
            name=UKCoordinateDimensionName.SAVINGS,
            status=UKCoordinateDimensionStatus.NOT_APPLICABLE,
            evidence_refs=("test:savings",),
        ),
        expiry=UKCoordinateDimension(
            name=UKCoordinateDimensionName.EXPIRY,
            status=UKCoordinateDimensionStatus.NOT_APPLICABLE,
            evidence_refs=("test:expiry",),
        ),
        prospective=UKCoordinateDimension(
            name=UKCoordinateDimensionName.PROSPECTIVE,
            status=UKCoordinateDimensionStatus.NOT_APPLICABLE,
            evidence_refs=("test:prospective",),
        ),
        source_cutoff=_dimension(UKCoordinateDimensionName.SOURCE_CUTOFF, "2026-02-01"),
        effect_checkpoint=UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="a" * 64,
            source_cutoff="2026-02-01",
            included_effect_ids=("effect-1",),
        ),
        keeper_manifestation=UKKeeperManifestation(
            kind=UKKeeperManifestationKind.POINT_IN_TIME,
            locator="https://example.test/ukpga/2020/17/2026-01-01/data.xml",
            digest="b" * 64,
            legal_as_of=legal_as_of,
            effect_checkpoint=UKEffectCheckpointKind.APPLIED_ONLY,
            outstanding_unapplied_effects=False,
            source_status="available",
        ),
    )


def test_exact_coordinates_are_required_for_comparison() -> None:
    left = _coordinate()
    right = _coordinate()
    result = compare_uk_state_coordinates(left, right)
    assert result.status is UKCheckpointCommensurabilityStatus.EXACT
    assert result.blocking is False
    assert left.coordinate_digest == right.coordinate_digest


def test_effect_checkpoint_rejects_untyped_text_fields() -> None:
    with pytest.raises(TypeError, match="account_root/source_cutoff"):
        UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root=cast(Any, 42),
            source_cutoff="2026-02-01",
        )
    with pytest.raises(TypeError, match="account_root/source_cutoff"):
        UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="a" * 64,
            source_cutoff=cast(Any, 20260201),
        )


def test_coordinate_carriers_reject_list_shaped_semantic_lanes() -> None:
    with pytest.raises(TypeError, match="evidence_refs must be a tuple"):
        UKCoordinateDimension(
            name=UKCoordinateDimensionName.EXTENT,
            status=UKCoordinateDimensionStatus.RESOLVED,
            value="E+W",
            evidence_refs=cast(Any, ["source:extent"]),
        )
    with pytest.raises(TypeError, match="included_effect_ids must be a tuple"):
        UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="a" * 64,
            source_cutoff="2026-02-01",
            included_effect_ids=cast(Any, ["effect-1"]),
        )
    with pytest.raises(TypeError, match="mismatched_dimensions must be a tuple"):
        UKCheckpointCommensurability(
            left_digest="a" * 64,
            right_digest="b" * 64,
            status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
            mismatched_dimensions=cast(Any, ["extent"]),
            reason="extent differs",
        )
def test_effect_checkpoint_requires_a_lowercase_account_root() -> None:
    with pytest.raises(ValueError, match="account_root must be lowercase SHA-256"):
        UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="not-a-root",
            source_cutoff="2026-02-01",
        )


def test_legal_state_coordinate_rejects_untyped_identity_fields() -> None:
    with pytest.raises(TypeError, match="statute_id must be text"):
        replace(_coordinate(), statute_id=cast(Any, 17))
    with pytest.raises(TypeError, match="coordinate_schema must be text"):
        replace(_coordinate(), coordinate_schema=cast(Any, 17))


def test_commensurability_rejects_untyped_status() -> None:
    with pytest.raises(TypeError, match="commensurability status"):
        # The runtime carrier must not accept a serialized status string at the
        # semantic waist; deserialization belongs to an explicit adapter.
        UKCheckpointCommensurability(
            left_digest="a" * 64,
            right_digest="b" * 64,
            status=cast(Any, "exact"),
        )


def test_commensurability_rejects_malformed_checkpoint_digest() -> None:
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        UKCheckpointCommensurability(
            left_digest="not-a-digest",
            right_digest="b" * 64,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        )


def test_exact_commensurability_requires_both_checkpoint_digests() -> None:
    with pytest.raises(ValueError, match="both coordinate digests"):
        UKCheckpointCommensurability(
            left_digest="",
            right_digest="b" * 64,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        )


def test_blocked_commensurability_requires_reason() -> None:
    with pytest.raises(ValueError, match="blocked commensurability"):
        UKCheckpointCommensurability(
            left_digest="",
            right_digest="",
            status=UKCheckpointCommensurabilityStatus.UNKNOWN,
        )


def test_commensurability_ignores_evidence_and_keeper_manifestation_identity() -> None:
    left = _coordinate()
    right = replace(
        left,
        extent=replace(left.extent, evidence_refs=("independent-source:extent",)),
        keeper_manifestation=replace(
            left.keeper_manifestation,
            kind=UKKeeperManifestationKind.LATEST_REVISED,
            locator="https://keeper.example/revised.xml",
            digest="c" * 64,
            legal_as_of="",
            source_status="revised-keeper",
        ),
    )

    result = compare_uk_state_coordinates(left, right)

    assert result.comparable is True
    assert result.status is UKCheckpointCommensurabilityStatus.EXACT
    assert result.mismatched_dimensions == ()
    assert "extent" in result.matched_dimensions
    assert left.coordinate_digest != right.coordinate_digest


def test_outstanding_keeper_effects_block_even_matching_legal_dimensions() -> None:
    coordinate = _coordinate()
    outstanding = replace(
        coordinate,
        keeper_manifestation=replace(
            coordinate.keeper_manifestation,
            outstanding_unapplied_effects=True,
        ),
    )

    result = compare_uk_state_coordinates(coordinate, outstanding)

    assert result.status is UKCheckpointCommensurabilityStatus.NON_COMMENSURATE
    assert result.comparable is False
    assert result.mismatched_dimensions == (
        "keeper_manifestation.outstanding_unapplied_effects",
    )
    assert result.blocking_findings == (
        "uk_state_coordinate.dimension_mismatch",
        "uk_state_coordinate.keeper_outstanding_unapplied_effects",
    )


def test_coordinate_mismatch_is_blocking_and_dimension_named() -> None:
    result = compare_uk_state_coordinates(_coordinate(), _coordinate(extent="S"))
    assert result.status is UKCheckpointCommensurabilityStatus.NON_COMMENSURATE
    assert result.blocking is True
    assert result.mismatched_dimensions == ("extent",)


def test_unknown_coordinate_never_becomes_current_or_all_territories() -> None:
    coordinate = _coordinate()
    unknown_as_of = UKCoordinateDimension(
        name=UKCoordinateDimensionName.LEGAL_AS_OF,
        status=UKCoordinateDimensionStatus.UNKNOWN,
        reason="keeper date was not supplied",
    )
    unknown = replace(coordinate, legal_as_of=unknown_as_of)
    result = compare_uk_state_coordinates(unknown, unknown)
    assert result.status is UKCheckpointCommensurabilityStatus.UNKNOWN
    assert result.blocking is True


def test_effect_coordinate_join_conserves_effects_and_marks_savings_manual() -> None:
    effect = UKEffectRecord(
        effect_id="effect-1",
        effect_type="repealed",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        savings_references=[{"ref": "section 9", "uri": "", "text": ""}],
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    joined = derive_uk_effect_coordinate_dispositions((effect,), (source_disposition,))
    assert len(joined) == 1
    assert joined[0].effect_id == "effect-1"
    assert joined[0].temporal is UKEffectTerminal.RESOLVED
    assert joined[0].extent is UKEffectTerminal.RESOLVED
    assert joined[0].application is UKEffectTerminal.SOURCE_MISSING
    assert joined[0].purpose is UKEffectTerminal.SOURCE_MISSING
    assert joined[0].savings is UKEffectTerminal.MANUAL_FRONTIER
    assert joined[0].expiry is UKEffectTerminal.SOURCE_MISSING
    assert "application_dimension_source_missing" in joined[0].reasons
    assert joined[0].finding_rule_ids
    assert joined[0].terminal is False


def test_effect_coordinate_marks_multiple_feed_dates_as_temporal_conflict() -> None:
    effect = UKEffectRecord(
        effect_id="effect-multiple-dates",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        in_force_dates=[
            {"date": "2020-01-01", "prospective": "false"},
            {"date": "2021-01-01", "prospective": "false"},
        ],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    joined = derive_uk_effect_coordinate_dispositions((effect,), (source_disposition,))

    assert source_disposition.temporal_status == "source_date_ambiguous"
    assert joined[0].temporal is UKEffectTerminal.CONFLICT
    assert "multiple_in_force_dates_conflict" in joined[0].reasons
    assert joined[0].prospective is UKEffectTerminal.UNKNOWN
    assert joined[0].terminal is False


def test_effect_coordinate_marks_unparseable_date_as_source_missing() -> None:
    effect = UKEffectRecord(
        effect_id="effect-unparseable-date",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        in_force_dates=[{"date": "not-a-date", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    dimensions = tuple(
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=dimension,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=(f"source:{dimension.value}",),
        )
        for dimension in (
            UKCoordinateDimensionName.APPLICATION,
            UKCoordinateDimensionName.PURPOSE,
            UKCoordinateDimensionName.EXPIRY,
        )
    )

    joined = derive_uk_effect_coordinate_dispositions(
        (effect,),
        (source_disposition,),
        dimension_evidence=dimensions,
    )

    assert source_disposition.temporal_status == "source_date_unparseable"
    assert joined[0].temporal is UKEffectTerminal.SOURCE_MISSING
    assert joined[0].prospective is UKEffectTerminal.SOURCE_MISSING
    assert "temporal_dimension_source_missing" in joined[0].reasons
    assert "prospective_dimension_source_missing" in joined[0].reasons
    assert joined[0].finding_rule_ids == (
        "uk_state_coordinate.effect_dimension_source_missing",
    )
    assert joined[0].terminal is False


@pytest.mark.parametrize(
    ("effect_extent", "affected_extent", "expected_status"),
    (
        ("Atlantis", "", "extent_witness_unparsed"),
        ("", "E+W", "extent_witness_only_on_affected_act"),
    ),
)
def test_effect_coordinate_marks_unusable_extent_witness_as_source_missing(
    effect_extent: str,
    affected_extent: str,
    expected_status: str,
) -> None:
    effect = UKEffectRecord(
        effect_id=f"effect-{expected_status}",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent=effect_extent,
        affected_extent=affected_extent,
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    dimensions = tuple(
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=dimension,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=(f"source:{dimension.value}",),
        )
        for dimension in (
            UKCoordinateDimensionName.APPLICATION,
            UKCoordinateDimensionName.PURPOSE,
            UKCoordinateDimensionName.EXPIRY,
        )
    )

    joined = derive_uk_effect_coordinate_dispositions(
        (effect,),
        (source_disposition,),
        dimension_evidence=dimensions,
    )

    assert source_disposition.extent_status == expected_status
    assert joined[0].extent is UKEffectTerminal.SOURCE_MISSING
    assert "extent_dimension_source_missing" in joined[0].reasons
    assert joined[0].finding_rule_ids == (
        "uk_state_coordinate.effect_dimension_source_missing",
    )
    assert joined[0].terminal is False


def test_effect_coordinate_rejects_unexplained_blocked_carrier() -> None:
    with pytest.raises(ValueError, match="blocked effect coordinate requires reasons"):
        UKEffectCoordinateDisposition(
            effect_id="effect-invalid-blocked",
            temporal=UKEffectTerminal.CONFLICT,
            extent=UKEffectTerminal.RESOLVED,
            application=UKEffectTerminal.RESOLVED,
            purpose=UKEffectTerminal.RESOLVED,
            savings=UKEffectTerminal.NOT_APPLICABLE,
            expiry=UKEffectTerminal.RESOLVED,
            prospective=UKEffectTerminal.NOT_APPLICABLE,
        )

    with pytest.raises(ValueError, match="source-missing effect coordinate"):
        UKEffectCoordinateDisposition(
            effect_id="effect-invalid-source-missing",
            temporal=UKEffectTerminal.SOURCE_MISSING,
            extent=UKEffectTerminal.RESOLVED,
            application=UKEffectTerminal.RESOLVED,
            purpose=UKEffectTerminal.RESOLVED,
            savings=UKEffectTerminal.NOT_APPLICABLE,
            expiry=UKEffectTerminal.RESOLVED,
            prospective=UKEffectTerminal.NOT_APPLICABLE,
            reasons=("temporal_dimension_source_missing",),
        )

    with pytest.raises(TypeError, match="source_refs must be a tuple"):
        UKEffectDimensionEvidence(
            effect_id="effect-invalid-refs",
            dimension=UKCoordinateDimensionName.PURPOSE,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=cast(Any, ["source:purpose"]),
        )

    with pytest.raises(TypeError, match="dimension_evidence must be a tuple"):
        UKEffectCoordinateDisposition(
            effect_id="effect-invalid-evidence",
            temporal=UKEffectTerminal.RESOLVED,
            extent=UKEffectTerminal.RESOLVED,
            application=UKEffectTerminal.NOT_APPLICABLE,
            purpose=UKEffectTerminal.NOT_APPLICABLE,
            savings=UKEffectTerminal.NOT_APPLICABLE,
            expiry=UKEffectTerminal.NOT_APPLICABLE,
            prospective=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=("source:all",),
            dimension_evidence=cast(Any, []),
        )


def test_effect_coordinate_not_applicable_requires_typed_dimension_owner() -> None:
    effect = UKEffectRecord(
        effect_id="effect-1",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    dimensions = tuple(
        UKEffectDimensionEvidence(
            effect_id="effect-1",
            dimension=dimension,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=(f"source:{dimension.value}",),
        )
        for dimension in (
            UKCoordinateDimensionName.APPLICATION,
            UKCoordinateDimensionName.PURPOSE,
            UKCoordinateDimensionName.EXPIRY,
        )
    )
    joined = derive_uk_effect_coordinate_dispositions(
        (effect,),
        (source_disposition,),
        dimension_evidence=dimensions,
    )

    assert joined[0].application is UKEffectTerminal.NOT_APPLICABLE
    assert joined[0].purpose is UKEffectTerminal.NOT_APPLICABLE
    assert joined[0].expiry is UKEffectTerminal.NOT_APPLICABLE
    assert joined[0].terminal is True
    assert joined[0].finding_rule_ids == ()


def test_effect_coordinate_preserves_blocked_optional_dimension_owner_reason() -> None:
    effect = UKEffectRecord(
        effect_id="effect-purpose-blocked",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    dimensions = (
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=UKCoordinateDimensionName.APPLICATION,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=("source:application",),
        ),
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=UKCoordinateDimensionName.PURPOSE,
            status=UKEffectTerminal.UNKNOWN,
            reason="purpose depends on an unprovided instrument",
        ),
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=UKCoordinateDimensionName.EXPIRY,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=("source:expiry",),
        ),
    )

    joined = derive_uk_effect_coordinate_dispositions(
        (effect,),
        (source_disposition,),
        dimension_evidence=dimensions,
    )

    assert joined[0].purpose is UKEffectTerminal.UNKNOWN
    assert "purpose_dimension_unknown" in joined[0].reasons
    assert "purpose depends on an unprovided instrument" in joined[0].reasons
    assert joined[0].finding_rule_ids == ()
    assert joined[0].terminal is False


def test_effect_coordinate_types_feed_application_conflict_with_reason() -> None:
    effect = UKEffectRecord(
        effect_id="effect-application-conflict",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        affecting_territorial_application="E",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    dimensions = (
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=UKCoordinateDimensionName.APPLICATION,
            status=UKEffectTerminal.UNKNOWN,
            reason="application owner conflicts with the feed carrier",
        ),
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=UKCoordinateDimensionName.PURPOSE,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=("source:purpose",),
        ),
        UKEffectDimensionEvidence(
            effect_id=effect.effect_id,
            dimension=UKCoordinateDimensionName.EXPIRY,
            status=UKEffectTerminal.NOT_APPLICABLE,
            source_refs=("source:expiry",),
        ),
    )

    joined = derive_uk_effect_coordinate_dispositions(
        (effect,),
        (source_disposition,),
        dimension_evidence=dimensions,
    )

    assert joined[0].application is UKEffectTerminal.CONFLICT
    assert "application_dimension_conflict" in joined[0].reasons
    assert "application owner conflicts with the feed carrier" in joined[0].reasons
    assert joined[0].terminal is False


def test_effect_coordinate_rejects_duplicate_dimension_owner() -> None:
    effect = UKEffectRecord(
        effect_id="effect-1",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="",
        affected_year="",
        affected_number="",
        affected_provisions="section 1",
        affecting_uri="",
        affecting_class="",
        affecting_year="",
        affecting_number="",
        affecting_provisions="",
        affecting_title="",
        affecting_effects_extent="E+W",
        in_force_dates=[{"date": "2020-01-01", "prospective": "false"}],
    )
    source_disposition = derive_uk_temporal_extent_dispositions((effect,))[0]
    owner = UKEffectDimensionEvidence(
        effect_id="effect-1",
        dimension=UKCoordinateDimensionName.PURPOSE,
        status=UKEffectTerminal.NOT_APPLICABLE,
        source_refs=("source:purpose",),
    )

    with pytest.raises(ValueError, match="duplicate effect dimension evidence"):
        derive_uk_effect_coordinate_dispositions(
            (effect,),
            (source_disposition,),
            dimension_evidence=(owner, owner),
        )
