"""Focused Finland recovery_temporal_proof_projector typed-until-nest pins."""

from lawvm.core.temporal_resolution import (
    TEMPORAL_RECOVERY_FAMILY,
    TEMPORAL_UNRESOLVED_CONTINGENT,
    TemporalResolutionEvidence,
)
from lawvm.finland.recovery_temporal_proof_projector import (
    _temporal_resolution_evidence_from_projection_row,
    temporal_resolution_evidence_rows_from_projection_rows,
)


def test_temporal_resolution_evidence_from_projection_row_stays_typed_until_nest() -> None:
    row = {
        "kind": "TIME.CONTINGENT_EFFECTIVE_DATE",
        "message": "Effective date is contingent.",
        "source": "2020/1",
        "detail": {"step": "contingent_text"},
    }

    typed = _temporal_resolution_evidence_from_projection_row(
        row,
        fail_reason_set={"TIME.CONTINGENT_EFFECTIVE_DATE"},
    )
    assert type(typed) is TemporalResolutionEvidence

    expected_wire = typed.to_diagnostic_detail()
    rows_out: list[dict[str, object]] = []
    rows_out.append(expected_wire)
    assert rows_out[0] == expected_wire
    assert rows_out[0]["temporal_resolution_status"] == TEMPORAL_UNRESOLVED_CONTINGENT
    assert rows_out[0]["family"] == TEMPORAL_RECOVERY_FAMILY
    assert rows_out[0]["strict_disposition"] == "block"
    assert rows_out[0]["step"] == "contingent_text"


def test_temporal_resolution_evidence_rows_flatten_only_at_append() -> None:
    projection_row = {
        "kind": "TIME.ESTIMATED_EFFECTIVE_DATE",
        "message": "Estimated.",
        "source": "2021/2",
        "detail": {"step": "publication_date"},
    }
    typed = _temporal_resolution_evidence_from_projection_row(
        projection_row,
        fail_reason_set=set(),
    )
    assert type(typed) is TemporalResolutionEvidence

    rows = temporal_resolution_evidence_rows_from_projection_rows((projection_row,))
    assert rows == (typed.to_diagnostic_detail(),)
