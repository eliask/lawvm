"""Typed metadata invariants for agreement residual/report surfaces."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.agreement_residual import (
    AgreementResidual,
    AgreementSurface,
    agreement_surface_evidence_report,
    agreement_surface_from_residuals,
)


def _residual() -> AgreementResidual:
    return AgreementResidual(
        residual_id="agreement:1",
        jurisdiction="fi",
        agreement_surface="replay_vs_oracle",
        family="non_commensurable_surface",
        agreement_residual_status="frontier",
        owner_phase="oracle_adjudication",
        rule_id="fi.agreement.frontier",
        source_artifact_id="2001/1234",
        missing_proofs=("compare_projection_review",),
        safe_default="classify_without_replay_promotion",
        forbidden_shortcuts=("oracle_as_source_truth",),
    )


def _surface() -> AgreementSurface:
    return agreement_surface_from_residuals(
        (),
        jurisdiction="fi",
        agreement_surface="replay_vs_oracle",
        materialization_id="fi:2001/1234:materialization",
        comparison_target_id="oracle:2001/1234",
        comparison_kind="residual_classification",
    )


def test_agreement_residual_rejects_untyped_direct_metadata() -> None:
    residual = _residual()

    with pytest.raises(TypeError, match="source_artifact_id.*string"):
        replace(residual, source_artifact_id=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        replace(residual, safe_default=cast(Any, 1))
    with pytest.raises(TypeError, match="missing_proofs.*strings"):
        replace(residual, missing_proofs=cast(Any, ("proof", 1)))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        replace(residual, forbidden_shortcuts=cast(Any, ["shortcut"]))


def test_agreement_surface_rejects_untyped_direct_metadata() -> None:
    surface = _surface()

    with pytest.raises(TypeError, match="profile_id.*string"):
        replace(surface, profile_id=cast(Any, 1))
    with pytest.raises(TypeError, match="residuals.*tuple"):
        replace(surface, residuals=cast(Any, [_residual()]))


def test_agreement_mapping_boundary_normalizes_wire_sequences() -> None:
    payload = _residual().to_dict()
    surface = agreement_surface_from_residuals(
        (payload,),
        jurisdiction="fi",
        agreement_surface="replay_vs_oracle",
        materialization_id="fi:2001/1234:materialization",
        comparison_target_id="oracle:2001/1234",
        comparison_kind="residual_classification",
    )

    assert surface.residuals[0].missing_proofs == ("compare_projection_review",)
    assert surface.residuals[0].forbidden_shortcuts == ("oracle_as_source_truth",)


def test_agreement_mapping_boundary_rejects_malformed_residual_rows() -> None:
    base = {
        "jurisdiction": "fi",
        "agreement_surface": "replay_vs_oracle",
        "materialization_id": "fi:2001/1234:materialization",
        "comparison_target_id": "oracle:2001/1234",
        "comparison_kind": "residual_classification",
    }
    with pytest.raises(
        TypeError,
        match=r"AgreementSurface\.residuals\[1\].*AgreementResidual or mapping",
    ):
        agreement_surface_evidence_report(
            cast(
                Any,
                {
                    **base,
                    "residuals": [_residual().to_dict(), object()],
                },
            )
        )

    with pytest.raises(
        TypeError,
        match="AgreementSurface.residuals.*list/tuple",
    ):
        agreement_surface_evidence_report(
            cast(Any, {**base, "residuals": object()})
        )


def test_agreement_residual_keeps_optional_source_artifact_empty() -> None:
    residual = replace(_residual(), source_artifact_id="")
    assert residual.source_artifact_id == ""
