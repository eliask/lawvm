from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.diagnostic_records import validate_diagnostic_detail
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.temporal_resolution import (
    TEMPORAL_CERTIFIED_UNTRIGGERED,
    TEMPORAL_FUTURE_EFFECTIVE_DATE,
    TEMPORAL_SOURCE_BACKED_OVERRIDE,
    TemporalResolutionStatus,
    TemporalResolutionEvidence,
)

def test_temporal_resolution_evidence_projects_diagnostic_detail() -> None:
    detail = TemporalResolutionEvidence(
        rule_id="test_temporal_source_override",
        phase="lowering",
        reason="source metadata supplied the missing date",
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        effective_date="2025-01-02",
        source_locator="source://instrument",
        authority_layer="SOURCE_METADATA",
        detail={"effect_id": "e1"},
    ).to_diagnostic_detail()

    assert detail == {
        "rule_id": "test_temporal_source_override",
        "phase": "lowering",
        "blocking": False,
        "strict_disposition": "record",
        "quirks_disposition": "record",
        "family": "temporal_resolution",
        "reason": "source metadata supplied the missing date",
        "temporal_resolution_status": "source_backed_override",
        "effective_date": "2025-01-02",
        "source_locator": "source://instrument",
        "authority_layer": "SOURCE_METADATA",
        "effect_id": "e1",
    }
    assert validate_diagnostic_detail(detail) == ()


def test_temporal_resolution_evidence_blocks_strict_when_blocking() -> None:
    detail = TemporalResolutionEvidence(
        rule_id="test_temporal_future",
        phase="temporal",
        reason="date is after the point in time",
        temporal_evidence_status=TEMPORAL_FUTURE_EFFECTIVE_DATE,
        effective_date="2025-03-01",
        as_of="2025-02-01",
        blocking=True,
    ).to_diagnostic_detail()

    assert detail["blocking"] is True
    assert detail["strict_disposition"] == "block"
    assert detail["temporal_resolution_status"] == "future_effective_date"
    assert validate_diagnostic_detail(detail) == ()


def test_temporal_resolution_evidence_projects_certified_untriggered_status() -> None:
    detail = TemporalResolutionEvidence(
        rule_id="test_temporal_certified_untriggered",
        phase="temporal",
        reason="coverage proves no trigger as of the query horizon",
        temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
        as_of="2026-04-07",
        source_locator="coverage://commencement-instruments",
    ).to_diagnostic_detail()

    assert detail["temporal_resolution_status"] == "certified_untriggered"
    assert detail["as_of"] == "2026-04-07"
    assert validate_diagnostic_detail(detail) == ()


def test_temporal_resolution_evidence_rejects_reserved_detail_keys() -> None:
    with pytest.raises(ValueError, match="effective_date"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="bad detail",
            temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
            effective_date="2025-01-02",
            detail={"effective_date": "2025-01-03"},
        )


def test_temporal_resolution_evidence_requires_dates_for_date_statuses() -> None:
    with pytest.raises(ValueError, match="requires effective_date"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="bad detail",
            temporal_evidence_status=TEMPORAL_FUTURE_EFFECTIVE_DATE,
        )


def test_temporal_resolution_evidence_rejects_unknown_status() -> None:
    with pytest.raises(ValueError, match="status must be one of"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="bad status",
            temporal_evidence_status=cast(TemporalResolutionStatus, "dateish"),
        )


def test_temporal_resolution_evidence_rejects_unknown_family() -> None:
    with pytest.raises(ValueError, match="family must be one of"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="bad family",
            temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
            effective_date="2025-01-02",
            family="commencement",
        )


def test_certified_untriggered_requires_authority_or_coverage_witness() -> None:
    with pytest.raises(ValueError, match="trigger_coverage"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="unwitnessed non-trigger claim",
            temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
            as_of="2026-04-07",
        )

    detail = TemporalResolutionEvidence(
        rule_id="test_temporal_coverage",
        phase="temporal",
        reason="coverage certificate proves no trigger",
        temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
        as_of="2026-04-07",
        detail={"trigger_coverage": "coverage://2026-04-07"},
    ).to_diagnostic_detail()
    assert detail["trigger_coverage"] == "coverage://2026-04-07"


def test_temporal_resolution_evidence_freezes_detail_payload() -> None:
    mutable_detail = {"trigger_coverage": {"sources": ["coverage://2026-04-07"]}}

    evidence = TemporalResolutionEvidence(
        rule_id="test_temporal_coverage",
        phase="temporal",
        reason="coverage certificate proves no trigger",
        temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
        as_of="2026-04-07",
        detail=mutable_detail,
    )

    mutable_detail["trigger_coverage"]["sources"].append("mutated")

    assert isinstance(evidence.detail, FrozenDict)
    assert evidence.detail["trigger_coverage"]["sources"] == (
        "coverage://2026-04-07",
    )
    diagnostic_detail = cast(dict[str, Any], evidence.to_diagnostic_detail())
    trigger_coverage = cast(dict[str, Any], diagnostic_detail["trigger_coverage"])
    assert trigger_coverage["sources"] == (
        "coverage://2026-04-07",
    )


def test_temporal_resolution_evidence_detail_default_is_frozen_dict() -> None:
    evidence = TemporalResolutionEvidence(
        rule_id="test_temporal_default_detail",
        phase="temporal",
        reason="coverage certificate proves no trigger",
        temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
        as_of="2026-04-07",
        source_locator="coverage://commencement-instruments",
    )
    assert type(evidence.detail) is FrozenDict
    assert evidence.detail == FrozenDict()
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, evidence.detail)["injected"] = True

def test_temporal_resolution_evidence_rejects_malformed_detail() -> None:
    with pytest.raises(TypeError, match="detail must be a mapping"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="bad detail",
            temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
            detail=cast(Any, []),
        )


def test_temporal_resolution_evidence_rejects_non_string_detail_keys() -> None:
    with pytest.raises(TypeError, match="detail keys must be strings"):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad",
            phase="temporal",
            reason="bad detail key",
            temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
            detail=cast(Any, {1: "coverage://2026-04-07"}),
        )


def test_temporal_resolution_evidence_rejects_unsupported_detail_values() -> None:
    with pytest.raises(
        TypeError,
        match=r"TemporalResolutionEvidence\.detail\.unsupported.*frozen_values\.diagnostic_value",
    ):
        TemporalResolutionEvidence(
            rule_id="test_temporal_bad_value",
            phase="temporal",
            reason="bad detail value",
            temporal_evidence_status=TEMPORAL_CERTIFIED_UNTRIGGERED,
            detail={"unsupported": object()},
        )


def test_temporal_resolution_evidence_rejects_untyped_direct_metadata() -> None:
    evidence = TemporalResolutionEvidence(
        rule_id="test_temporal_source_override",
        phase="lowering",
        reason="source metadata supplied the missing date",
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        effective_date="2025-01-02",
    )

    with pytest.raises(TypeError, match="rule_id.*string"):
        replace(evidence, rule_id=cast(Any, 1))
    with pytest.raises(TypeError, match="temporal_evidence_status.*string"):
        replace(evidence, temporal_evidence_status=cast(Any, 1))
    with pytest.raises(TypeError, match="effective_date.*string"):
        replace(evidence, effective_date=cast(Any, 2025))
    with pytest.raises(TypeError, match="as_of.*string"):
        replace(evidence, as_of=cast(Any, 2025))
    with pytest.raises(TypeError, match="blocking.*boolean"):
        replace(evidence, blocking=cast(Any, 1))
    with pytest.raises(TypeError, match="quirks_disposition.*QuirksDisposition"):
        replace(evidence, quirks_disposition=cast(Any, "record"))
