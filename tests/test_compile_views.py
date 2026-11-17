import pytest

from lawvm.core.compile_views import (
    projection_rows_from_findings,
    quirks_used_from_findings,
    source_completeness_issues_from_findings,
    source_pathology_rows_from_findings,
)
from lawvm.core.phase_result import Finding, OBSERVATION_ROLE, OBLIGATION_ROLE

def test_projection_rows_from_findings_sorts_by_role_then_kind() -> None:
    findings = (
        Finding(
            kind="ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
            role=OBLIGATION_ROLE,
            stage="apply",
            detail={},
            blocking=True,
        ),
        Finding(
            kind="ELAB.MISSING_PAYLOAD_SURFACE",
            role=OBSERVATION_ROLE,
            stage="apply",
            detail={},
            blocking=False,
        ),
    )

    rows = projection_rows_from_findings(findings)

    assert [row["kind"] for row in rows] == [
        "ELAB.MISSING_PAYLOAD_SURFACE",
        "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
    ]


def test_source_pathology_rows_from_findings_deduplicates_equivalent_rows() -> None:
    findings = (
        Finding(
            kind="ELAB.SOURCE_PATHOLOGY",
            role=OBSERVATION_ROLE,
            stage="elab",
            source_statute="2024/1",
            detail={
                "code": "PARTIAL_WHOLE_SECTION_PAYLOAD",
                "message": "partial whole-section payload",
                "target_unit_kind": "section",
                "target_label": "3",
                "detail": {"diagnostic_reason": "shape"},
            },
        ),
        Finding(
            kind="ELAB.SOURCE_PATHOLOGY",
            role=OBSERVATION_ROLE,
            stage="elab",
            source_statute="2024/1",
            detail={
                "code": "PARTIAL_WHOLE_SECTION_PAYLOAD",
                "message": "partial whole-section payload",
                "target_unit_kind": "section",
                "target_label": "3",
                "detail": {"diagnostic_reason": "shape"},
            },
        ),
    )

    rows = source_pathology_rows_from_findings(findings)

    assert len(rows) == 1
    assert rows[0]["code"] == "PARTIAL_WHOLE_SECTION_PAYLOAD"


def test_source_pathology_rows_from_findings_prefers_native_apply_row_over_elab_aliases() -> None:
    findings = (
        Finding(
            kind="ELAB.SOURCE_PATHOLOGY",
            role=OBSERVATION_ROLE,
            stage="elab",
            source_statute="2024/1",
            detail={
                "code": "PARTIAL_WHOLE_SECTION_PAYLOAD",
                "message": "legacy elab message",
                "target_unit_kind": "section",
                "target_label": "3",
                "detail": {"diagnostic_reason": "shape"},
            },
        ),
        Finding(
            kind="RUNTIME.VIOLATION",
            role="violation",
            stage="apply",
            source_statute="2024/1",
            detail={
                "barrier_code": "APPLY.SOURCE_PATHOLOGY_DETECTED",
                "code": "PARTIAL_WHOLE_SECTION_PAYLOAD",
                "message": "native apply message",
                "target_unit_kind": "section",
                "target_label": "3",
                "detail": {"diagnostic_reason": "shape"},
            },
            blocking=True,
        ),
    )

    rows = source_pathology_rows_from_findings(findings)

    assert len(rows) == 1
    assert rows[0]["code"] == "PARTIAL_WHOLE_SECTION_PAYLOAD"
    assert rows[0]["message"] == "native apply message"


def test_source_pathology_rows_preserve_flattened_source_pathology_detail() -> None:
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role=OBSERVATION_ROLE,
        stage="replay",
        source_statute="2013/264",
        detail={
            "code": "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            "message": "timeline export withheld",
            "target_unit_kind": "section",
            "target_label": "chapter:7/section:2",
            "rule_id": "fi.timeline_export_authority_unresolved.v1",
            "op_id": "op_0",
            "reason_code": "landed_exact_unowned_migration_events",
            "source_clause": "lisätään uusi 2 §",
        },
    )

    rows = source_pathology_rows_from_findings((finding,))

    assert rows[0]["detail"] == {
        "rule_id": "fi.timeline_export_authority_unresolved.v1",
        "op_id": "op_0",
        "reason_code": "landed_exact_unowned_migration_events",
        "source_clause": "lisätään uusi 2 §",
    }


def test_source_pathology_projection_rejects_untyped_selected_detail() -> None:
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role=OBSERVATION_ROLE,
        stage="elab",
        detail={
            "code": 1,
            "message": "malformed code witness",
            "target_unit_kind": "section",
            "target_label": "3",
        },
    )

    with pytest.raises(TypeError, match=r"CompileViews\.code must be a string"):
        source_pathology_rows_from_findings((finding,))


def test_source_pathology_projection_ignores_scalar_detail_on_generic_findings() -> None:
    finding = Finding(
        kind="LOWER.CLAUSE_AST_NODE_UNSUPPORTED_GENERIC_LOWERING",
        role=OBSERVATION_ROLE,
        stage="lower",
        detail={"detail": "meta_kind=commencement"},
    )

    assert source_pathology_rows_from_findings((finding,)) == ()


@pytest.mark.parametrize("code", ["AUDIT_DIAGNOSTIC", 7])
@pytest.mark.parametrize(
    "kind",
    [
        "EVID.FI_AMENDMENT_VERTICAL_OUTSIDE_SELECTED_FAMILY_COMPATIBILITY",
        "EVID.FI_SOURCE_GROUP_BINDING_QUALIFIED",
    ],
)
def test_generic_code_does_not_reclassify_a_finding_as_source_pathology(
    kind: str, code: str | int,
) -> None:
    finding = Finding(
        kind=kind,
        role=OBSERVATION_ROLE,
        stage="replay",
        detail={"code": code, "detail": "retained non-authorizing evidence"},
    )

    assert source_pathology_rows_from_findings((finding,)) == ()
    (projected,) = projection_rows_from_findings((finding,))
    assert projected["kind"] == kind
    assert projected["detail"] == {
        "code": code, "detail": "retained non-authorizing evidence",
    }


def test_compile_views_rejects_untyped_nested_detail_and_projection_fields() -> None:
    nested_detail = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role=OBSERVATION_ROLE,
        stage="elab",
        detail={
            "code": "PATHOLOGY",
            "detail": ["not", "a", "mapping"],
        },
    )
    with pytest.raises(TypeError, match=r"CompileViews\.detail must be a mapping"):
        source_pathology_rows_from_findings((nested_detail,))

    malformed_projection = Finding(
        kind="ELAB.MISSING_PAYLOAD_SURFACE",
        role=OBSERVATION_ROLE,
        stage="elab",
        detail={"message": 1},
    )
    with pytest.raises(TypeError, match=r"CompileViews\.message must be a string"):
        projection_rows_from_findings((malformed_projection,))

    malformed_barrier = Finding(
        kind="RUNTIME.VIOLATION",
        role="violation",
        stage="replay",
        detail={"barrier_code": 7},
        blocking=True,
    )
    with pytest.raises(TypeError, match=r"CompileViews\.barrier_code must be a string"):
        source_completeness_issues_from_findings((malformed_barrier,))


def test_quirks_used_from_findings_filters_to_governed_quirks_only() -> None:
    findings = (
        Finding(
            kind="ELAB.UNASSIGNED_SPARSE_SLOTS",
            role=OBSERVATION_ROLE,
            stage="elab",
            detail={},
        ),
        Finding(
            kind="RUNTIME.VIOLATION",
            role="violation",
            stage="apply",
            detail={},
            blocking=True,
        ),
    )

    result = quirks_used_from_findings(findings)

    assert tuple(f.kind for f in result) == ("ELAB.UNASSIGNED_SPARSE_SLOTS",)


def test_source_completeness_issues_from_findings_collects_obs_and_obligations() -> None:
    findings = (
        Finding(
            kind="ELAB.MISSING_PAYLOAD_SURFACE",
            role=OBSERVATION_ROLE,
            stage="elab",
            detail={},
        ),
        Finding(
            kind="APPLY.SOURCE_CORRECTED_BY_PATCH",
            role=OBLIGATION_ROLE,
            stage="replay",
            detail={},
            blocking=True,
        ),
        Finding(
            kind="ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
            role=OBLIGATION_ROLE,
            stage="elab",
            detail={},
            blocking=True,
        ),
        Finding(
            kind="RUNTIME.VIOLATION",
            role="violation",
            stage="replay",
            detail={"barrier_code": "APPLY.SOURCE_PATHOLOGY_DETECTED"},
            blocking=True,
        ),
    )

    issues = source_completeness_issues_from_findings(findings)

    assert tuple(f.kind for f in issues) == (
        "ELAB.MISSING_PAYLOAD_SURFACE",
        "APPLY.SOURCE_CORRECTED_BY_PATCH",
        "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
        "RUNTIME.VIOLATION",
    )
