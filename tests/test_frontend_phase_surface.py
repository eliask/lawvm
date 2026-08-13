"""Typed metadata invariants for frontend phase evidence surfaces."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frontend_phase_surface import (
    FrontendDiagnostic,
    FrontendPhaseRow,
    FrontendPhaseSurface,
    frontend_phase_surface_evidence_report,
)


def _diagnostic(
    *,
    severity: str = "warning",
    forbidden_shortcuts: tuple[str, ...] = ("drop_diagnostic",),
) -> FrontendDiagnostic:
    return FrontendDiagnostic(
        diagnostic_id="diag-1",
        jurisdiction="fi",
        frontend="finland.demo",
        phase="parse",
        severity=severity,
        rule_id="fi.demo.parse",
        message="parse residual",
        forbidden_shortcuts=forbidden_shortcuts,
    )


def _phase_row(
    *,
    input_artifacts: tuple[str, ...] = ("source_text",),
) -> FrontendPhaseRow:
    return FrontendPhaseRow(
        phase="parse",
        phase_status="reported",
        artifact_kind="ClauseAST",
        authority_role="surface_only",
        produced=True,
        input_artifacts=input_artifacts,
    )


def _surface(*, source_length: int = 12) -> FrontendPhaseSurface:
    return FrontendPhaseSurface(
        jurisdiction="fi",
        frontend="finland.demo",
        schema="lawvm.frontend_phase_surface.v1",
        truth_claim="phase diagnostics only",
        source_hash="abc123",
        source_length=source_length,
        authority_path=("source_text", "ClauseAST"),
        phase_rows=(_phase_row(),),
        diagnostics=(_diagnostic(),),
    )


def test_frontend_diagnostic_rejects_untyped_fields() -> None:
    with pytest.raises(TypeError, match="severity.*string"):
        _diagnostic(severity=cast(Any, 1))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        _diagnostic(forbidden_shortcuts=cast(Any, ["drop_diagnostic"]))
    with pytest.raises(
        TypeError,
        match=r"frontend_phase_surface\.diagnostic_detail_mapping",
    ):
        replace(_diagnostic(), detail=cast(Any, {1: "malformed witness"}))


def test_frontend_phase_row_rejects_untyped_sequences() -> None:
    with pytest.raises(TypeError, match="input_artifacts.*tuple"):
        _phase_row(input_artifacts=cast(Any, ["source_text"]))
    with pytest.raises(TypeError, match="input_artifacts.*strings"):
        _phase_row(input_artifacts=cast(Any, (1,)))
    with pytest.raises(
        TypeError,
        match=r"frontend_phase_surface\.phase_row_detail_mapping",
    ):
        replace(_phase_row(), detail=cast(Any, {1: "malformed witness"}))


def test_frontend_phase_surface_rejects_blank_native_sequence_entries() -> None:
    with pytest.raises(ValueError, match=r"frontend_phase_surface\.string_sequence"):
        _phase_row(input_artifacts=("  ",))

    with pytest.raises(ValueError, match=r"frontend_phase_surface\.string_sequence"):
        _diagnostic(forbidden_shortcuts=("",))


def test_frontend_phase_surface_rejects_bool_source_length_and_list_path() -> None:
    with pytest.raises(ValueError, match="source_length.*integer"):
        _surface(source_length=cast(Any, True))
    with pytest.raises(TypeError, match="authority_path.*tuple"):
        FrontendPhaseSurface(
            jurisdiction="fi",
            frontend="finland.demo",
            schema="lawvm.frontend_phase_surface.v1",
            truth_claim="phase diagnostics only",
            source_hash="abc123",
            source_length=12,
            authority_path=cast(Any, ["source_text"]),
        )
    with pytest.raises(
        TypeError,
        match=r"frontend_phase_surface\.surface_detail_mapping",
    ):
        replace(_surface(), detail=cast(Any, {1: "malformed witness"}))


def test_frontend_phase_surface_mapping_projection_keeps_wire_lists() -> None:
    report = frontend_phase_surface_evidence_report(
        {
            "jurisdiction": "fi",
            "frontend": "finland.demo",
            "schema": "lawvm.frontend_phase_surface.v1",
            "truth_claim": "phase diagnostics only",
            "source_hash": "abc123",
            "source_length": 12,
            "authority_path": ["source_text", "ClauseAST"],
            "phase_rows": [
                {
                    "phase": "parse",
                    "phase_status": "reported",
                    "artifact_kind": "ClauseAST",
                    "authority_role": "surface_only",
                    "produced": True,
                    "input_artifacts": ["source_text"],
                }
            ],
        }
    )
    report_data = cast(dict[str, Any], report.to_dict())

    summary = cast(dict[str, Any], report_data["summary"])
    rows = cast(list[dict[str, Any]], report_data["rows"])
    assert summary["authority_path"] == ["source_text", "ClauseAST"]
    assert rows[0]["input_artifacts"] == ["source_text"]


def test_frontend_phase_surface_projection_rejects_malformed_rows() -> None:
    base = {
        "jurisdiction": "fi",
        "frontend": "finland.demo",
        "schema": "lawvm.frontend_phase_surface.v1",
        "truth_claim": "phase diagnostics only",
        "source_hash": "abc123",
        "source_length": 12,
        "authority_path": ["source_text", "ClauseAST"],
    }
    with pytest.raises(TypeError, match=r"FrontendPhaseSurface.phase_rows\[1\].*mapping"):
        frontend_phase_surface_evidence_report(
            cast(
                Any,
                {
                    **base,
                    "phase_rows": [
                        {
                            "phase": "parse",
                            "phase_status": "reported",
                            "artifact_kind": "ClauseAST",
                            "authority_role": "surface_only",
                            "produced": True,
                        },
                        object(),
                    ],
                },
            )
        )

    with pytest.raises(TypeError, match="FrontendPhaseSurface.diagnostics.*list/tuple"):
        frontend_phase_surface_evidence_report(
            cast(Any, {**base, "diagnostics": object()})
        )


def test_frontend_phase_surface_mapping_projection_rejects_untyped_fields() -> None:
    base = {
        "jurisdiction": "fi",
        "frontend": "finland.demo",
        "schema": "lawvm.frontend_phase_surface.v1",
        "truth_claim": "phase diagnostics only",
        "source_hash": "abc123",
        "source_length": 12,
        "authority_path": ["source_text", "ClauseAST"],
        "phase_rows": [
            {
                "phase": "parse",
                "phase_status": "reported",
                "artifact_kind": "ClauseAST",
                "authority_role": "surface_only",
                "produced": True,
            }
        ],
    }
    with pytest.raises(TypeError, match="FrontendPhaseSurface.source_length.*integer"):
        frontend_phase_surface_evidence_report({**base, "source_length": "12"})
    with pytest.raises(TypeError, match="FrontendPhaseSurface.authority_path.*list/tuple"):
        frontend_phase_surface_evidence_report({**base, "authority_path": "source_text"})
    with pytest.raises(TypeError, match="FrontendPhaseRow.produced.*boolean"):
        frontend_phase_surface_evidence_report(
            {
                **base,
                "phase_rows": [
                    {
                        **base["phase_rows"][0],
                        "produced": "yes",
                    }
                ],
            }
        )
    with pytest.raises(TypeError, match="FrontendPhaseSurface.detail.*mapping"):
        frontend_phase_surface_evidence_report({**base, "detail": "not-a-mapping"})

    with pytest.raises(
        TypeError,
        match=r"frontend_phase_surface\.surface_detail_mapping",
    ):
        frontend_phase_surface_evidence_report({**base, "detail": None})

    with pytest.raises(
        TypeError,
        match=r"frontend_phase_surface\.phase_row_detail_mapping",
    ):
        frontend_phase_surface_evidence_report(
            {
                **base,
                "phase_rows": [{**base["phase_rows"][0], "detail": {1: "malformed witness"}}],
            }
        )

    diagnostic = {
        "diagnostic_id": "diag-1",
        "jurisdiction": "fi",
        "frontend": "finland.demo",
        "phase": "parse",
        "severity": "warning",
        "rule_id": "fi.demo.parse",
        "message": "parse residual",
        "blocking": "false",
    }
    with pytest.raises(TypeError, match="FrontendDiagnostic.blocking.*boolean"):
        frontend_phase_surface_evidence_report({**base, "diagnostics": [diagnostic]})
    with pytest.raises(
        TypeError,
        match=r"frontend_phase_surface\.diagnostic_detail_mapping",
    ):
        frontend_phase_surface_evidence_report(
            {
                **base,
                "diagnostics": [
                    {**diagnostic, "blocking": False, "detail": None}
                ],
            }
        )


def test_frontend_phase_surface_keeps_valid_typed_metadata() -> None:
    surface = _surface()
    assert surface.authority_path == ("source_text", "ClauseAST")
    assert surface.phase_rows[0].input_artifacts == ("source_text",)
    assert surface.diagnostics[0].forbidden_shortcuts == ("drop_diagnostic",)
