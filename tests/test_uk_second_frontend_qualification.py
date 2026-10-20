"""Production-path audit for UK's three second-frontend seams."""

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effects import (
    UKEffectRecord,
    load_effects_for_statute_from_archive,
)
from lawvm.uk_legislation.second_frontend_qualification import (
    UKSecondFrontendQualificationArea,
    UKSecondFrontendQualificationStatus,
    UKSecondFrontendRequirementCode,
    qualify_uk_second_frontend,
)

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_ARCHIVE = _UK_ARCHIVE

@pytest.mark.skipif(not _ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_uk_effect_owner_reports_exact_second_frontend_blockers() -> None:
    from farchive import Farchive

    try:
        with Farchive(str(_ARCHIVE), readonly=True) as archive:
            effects = tuple(
                load_effects_for_statute_from_archive("ukpga/1978/30", archive)
            )
    except RuntimeError as exc:
        # The checked-in fixture may be from an older farchive schema.  This is
        # an acquisition-environment residual, not an empty effect owner; keep
        # it explicit rather than converting it into a false qualification.
        if "incompatible" in str(exc) and "SCHEMA_VERSION" in str(exc):
            pytest.skip(f"UK farchive schema is incompatible: {exc}")
        raise

    assert effects
    assert all(type(effect) is UKEffectRecord for effect in effects)
    report = qualify_uk_second_frontend("ukpga/1978/30", effects)

    assert report.status is UKSecondFrontendQualificationStatus.BLOCKED_MISSING_OWNER
    assert not report.qualified
    assert report.source_facts.source_effect_count == len(effects)
    assert report.source_facts.missing_effect_id_count == 0
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    assert report.grants_execution_permit is False
    assert {item.area for item in report.requirements} == {
        UKSecondFrontendQualificationArea.FINITE_SELECTION,
        UKSecondFrontendQualificationArea.CNF,
        UKSecondFrontendQualificationArea.PUBLIC_CLAIMS,
    }
    assert {item.code for item in report.requirements} == set(
        UKSecondFrontendRequirementCode
    )
    assert report.has_requirement(
        UKSecondFrontendRequirementCode.FINITE_EXPECTED_UNIVERSE_ROOT_OWNER_MISSING
    )
    assert report.has_requirement(
        UKSecondFrontendRequirementCode.CNF_SELECTED_STATE_IDENTITY_OWNER_MISSING
    )
    assert report.has_requirement(
        UKSecondFrontendRequirementCode.PUBLIC_SCHEMA_DESCRIPTOR_OWNER_MISSING
    )

    canonical = report.to_canonical_dict()
    assert canonical["replay_authorized"] is False
    assert canonical["grants_execution_permit"] is False
    assert "affected_provisions" not in repr(canonical)

def test_empty_typed_effect_owner_does_not_satisfy_any_frontend_seam() -> None:
    report = qualify_uk_second_frontend("ukpga/1978/30", ())

    assert report.status is UKSecondFrontendQualificationStatus.BLOCKED_MISSING_OWNER
    assert report.source_facts.source_effect_count == 0
    assert {item.code for item in report.requirements} == set(
        UKSecondFrontendRequirementCode
    )
    assert report.qualified is False
