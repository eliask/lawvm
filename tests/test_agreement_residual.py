"""Typed metadata invariants for agreement residual/report surfaces."""

import json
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
    with pytest.raises(
        TypeError,
        match=r"agreement_residual\.typed_detail_mapping",
    ):
        replace(residual, detail=cast(Any, {1: "malformed witness"}))


def test_agreement_residual_rejects_blank_native_sequence_entries() -> None:
    with pytest.raises(ValueError, match=r"agreement_residual\.string_tuple"):
        replace(_residual(), missing_proofs=("  ",))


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


@pytest.mark.parametrize(
    ("field_name", "field_value", "message"),
    (
        ("family", 17, "AgreementResidual.family must be a string"),
        ("replay_count", "1", "AgreementResidual.replay_count must be an integer"),
        (
            "missing_proofs",
            "proof",
            "AgreementResidual.missing_proofs must be a list/tuple of strings",
        ),
        ("detail", "not-a-mapping", "AgreementResidual.detail must be a mapping"),
    ),
)
def test_agreement_mapping_boundary_rejects_untyped_fields(
    field_name: str, field_value: Any, message: str
) -> None:
    payload = _residual().to_dict()
    payload[field_name] = field_value

    with pytest.raises(TypeError, match=message):
        agreement_surface_evidence_report(
            {
                "jurisdiction": "fi",
                "agreement_surface": "replay_vs_oracle",
                "materialization_id": "fi:2001/1234:materialization",
                "comparison_target_id": "oracle:2001/1234",
                "comparison_kind": "residual_classification",
                "residuals": [payload],
            }
        )


def test_agreement_mapping_boundary_rejects_present_malformed_detail() -> None:
    payload = _residual().to_dict()
    base = {
        "jurisdiction": "fi",
        "agreement_surface": "replay_vs_oracle",
        "materialization_id": "fi:2001/1234:materialization",
        "comparison_target_id": "oracle:2001/1234",
        "comparison_kind": "residual_classification",
    }

    for detail in (None, {1: "malformed witness"}):
        with pytest.raises(
            TypeError,
            match=r"agreement_residual\.typed_detail_mapping",
        ):
            agreement_surface_evidence_report(
                {
                    **base,
                    "residuals": [{**payload, "detail": detail}],
                }
            )


def test_agreement_residual_keeps_optional_source_artifact_empty() -> None:
    residual = replace(_residual(), source_artifact_id="")
    assert residual.source_artifact_id == ""


def test_agreement_residual_wire_projection_is_exact() -> None:
    residual = replace(
        _residual(),
        detail={"witnesses": ("oracle",), "ratio": 0.5},
    )

    payload = residual.to_dict()

    assert payload["detail"] == {"witnesses": ["oracle"], "ratio": 0.5}
    assert json.dumps(payload, sort_keys=True)


def test_agreement_residual_rejects_unsupported_detail_at_construction() -> None:
    with pytest.raises(TypeError, match="AgreementResidual.detail.unsupported"):
        replace(_residual(), detail=cast(Any, {"unsupported": object()}))


def test_agreement_residual_freezes_nested_detail_at_construction() -> None:
    detail: dict[str, Any] = {"nested": {"labels": ["oracle", "replay"]}}
    residual = replace(_residual(), detail=cast(Any, detail))

    detail["nested"]["labels"].append("mutated")
    residual_detail = cast(Any, residual.detail)
    assert residual_detail["nested"]["labels"] == ("oracle", "replay")

def test_agreement_residual_detail_default_is_frozen_dict() -> None:
    from lawvm.core.frozen_values import FrozenDict

    residual = _residual()
    assert type(residual.detail) is FrozenDict
    assert residual.detail == FrozenDict()


def test_agreement_residual_detail_survives_caller_dict_mutation() -> None:
    from lawvm.core.frozen_values import FrozenDict

    caller_owned: dict[str, object] = {"witnesses": ["oracle"]}
    residual = replace(_residual(), detail=cast(Any, caller_owned))
    expected = residual.detail
    caller_owned["extra"] = "injected"
    caller_owned["witnesses"] = ["mutated"]
    assert residual.detail == expected
    assert residual.detail["witnesses"] == ("oracle",)
    assert isinstance(residual.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, residual.detail)["witnesses"] = ("mutated",)

