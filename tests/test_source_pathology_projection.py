"""Typed metadata invariants for passive source-pathology projections."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.source_pathology import (
    SourcePathologyProjection,
    source_pathology_evidence_report,
    source_pathology_projection,
)


def _projection() -> SourcePathologyProjection:
    return SourcePathologyProjection(
        pathology_id="pathology:1",
        jurisdiction="fi",
        source_artifact_id="2001/1234",
        pathology_kind="DESTRUCTIVE_SHAPE_LOSS_RISK",
        affected_phase="payload_elaboration",
        blocks_execution=True,
        suggested_lane="source_pathology",
        message="preserve the source witness",
        target_unit_kind="subsection",
        target_label="2",
        evidence_refs=("source.xml#p1",),
    )


def test_source_pathology_projection_is_a_non_positional_semantic_carrier() -> None:
    projection = _projection()
    assert not hasattr(projection, "__dict__")
    assert not hasattr(SourcePathologyProjection, "__match_args__")
    with pytest.raises(TypeError):
        SourcePathologyProjection("id", "fi", "act", "kind", "phase", True, "lane")  # type: ignore[call-arg]


def test_source_pathology_projection_rejects_untyped_direct_metadata() -> None:
    projection = _projection()

    with pytest.raises(TypeError, match="message.*string"):
        replace(projection, message=cast(Any, 1))
    with pytest.raises(TypeError, match="target_label.*string"):
        replace(projection, target_label=cast(Any, 1))
    with pytest.raises(TypeError, match="evidence_refs.*strings"):
        replace(projection, evidence_refs=cast(Any, ("source.xml#p1", 1)))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        replace(projection, forbidden_shortcuts=cast(Any, ["shortcut"]))
    with pytest.raises(
        TypeError,
        match=r"source_pathology\.typed_detail_mapping",
    ):
        replace(projection, detail=cast(Any, {1: "malformed witness"}))


def test_source_pathology_projection_rejects_unsupported_wire_detail() -> None:
    projection = replace(
        _projection(),
        detail={"unsupported": object()},
    )

    with pytest.raises(
        TypeError,
        match=r"wire value rejected at SourcePathologyProjection\.detail\.unsupported",
    ):
        projection.to_dict()


def test_source_pathology_mapping_boundary_projects_a_passive_row() -> None:
    projection = source_pathology_projection(
        {
            "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
            "message": "preserve the source witness",
            "source_statute": "2001/1234",
            "target_unit_kind": "subsection",
            "target_label": "2",
        },
        jurisdiction="fi",
        affected_phase="payload_elaboration",
        suggested_lane="source_pathology",
        blocks_execution=True,
    )
    report = source_pathology_evidence_report(projection, jurisdiction="fi")

    assert projection.source_artifact_id == "2001/1234"
    report_data = cast(dict[str, Any], report.to_dict())
    rows = cast(list[dict[str, Any]], report_data["rows"])
    assert rows[0]["effect_execution_authorization"] is False


def test_source_pathology_mapping_boundary_rejects_untyped_fields() -> None:
    base = {
        "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
        "message": "preserve the source witness",
        "source_statute": "2001/1234",
        "target_unit_kind": "subsection",
        "target_label": "2",
    }

    with pytest.raises(TypeError, match=r"SourcePathology\.code must be a string"):
        source_pathology_projection(
            {**base, "code": 1},
            jurisdiction="fi",
            affected_phase="payload_elaboration",
            suggested_lane="source_pathology",
            blocks_execution=True,
        )
    with pytest.raises(TypeError, match=r"SourcePathology\.message must be a string"):
        source_pathology_projection(
            {**base, "message": object()},
            jurisdiction="fi",
            affected_phase="payload_elaboration",
            suggested_lane="source_pathology",
            blocks_execution=True,
        )
    with pytest.raises(
        TypeError,
        match=r"source_pathology\.typed_detail_mapping",
    ):
        source_pathology_projection(
            {**base, "detail": ["not", "a", "mapping"]},
            jurisdiction="fi",
            affected_phase="payload_elaboration",
            suggested_lane="source_pathology",
            blocks_execution=True,
        )
    for detail in (None, {1: "malformed witness"}):
        with pytest.raises(
            TypeError,
            match=r"source_pathology\.typed_detail_mapping",
        ):
            source_pathology_projection(
                {**base, "detail": detail},
                jurisdiction="fi",
                affected_phase="payload_elaboration",
                suggested_lane="source_pathology",
                blocks_execution=True,
            )


def test_source_pathology_report_rejects_malformed_row_collections() -> None:
    valid = _projection()
    with pytest.raises(
        TypeError,
        match=r"SourcePathology\.pathologies\[1\].*pathology row or mapping",
    ):
        source_pathology_evidence_report(
            cast(Any, (valid, object())),
            jurisdiction="fi",
        )

    with pytest.raises(TypeError, match="SourcePathology.pathologies.*list/tuple"):
        source_pathology_evidence_report(
            cast(Any, "not-a-pathology-row-collection"),
            jurisdiction="fi",
        )


def test_source_pathology_projection_keeps_optional_text_empty() -> None:
    projection = replace(
        _projection(),
        message="",
        target_unit_kind="",
        target_label="",
    )
    assert projection.message == ""
    assert projection.target_unit_kind == ""
    assert projection.target_label == ""
