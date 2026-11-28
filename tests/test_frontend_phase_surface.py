"""Typed metadata invariants for frontend phase evidence surfaces."""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frontend_phase_surface import (
    FrontendDiagnostic,
    FrontendPhaseRow,
    FrontendPhaseSurface,
    frontend_phase_surface_evidence_report,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.frontend_contract import (
    CapabilityAuthorityStatus,
    CapabilityCheckerLevel,
    CapabilityCurrentnessStatus,
    CapabilityProfile,
    CapabilityProfileRegistry,
    CapabilityRegistryError,
    CapabilityStateOrigin,
    CapabilitySurfaceAvailability,
)
from lawvm.substrate.canonical_json import canonical_json_bytes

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


def test_frontend_phase_detail_rejects_unsupported_values_at_construction() -> None:
    with pytest.raises(TypeError, match=r"FrontendDiagnostic\.detail\.unsupported"):
        replace(_diagnostic(), detail={"unsupported": object()})
    with pytest.raises(TypeError, match=r"FrontendPhaseRow\.detail\.unsupported"):
        replace(_phase_row(), detail={"unsupported": object()})
    with pytest.raises(TypeError, match=r"FrontendPhaseSurface\.detail\.unsupported"):
        replace(_surface(), detail={"unsupported": object()})


def test_frontend_phase_detail_freezes_nested_evidence_at_construction() -> None:
    diagnostic = replace(
        _diagnostic(),
        detail={"nested": [{"marker": "observation"}, "tail"]},
    )

    assert diagnostic.detail["nested"] == (
        {"marker": "observation"},
        "tail",
    )
    with pytest.raises(TypeError):
        cast(Any, diagnostic.detail)["nested"] = ()


def test_frontend_phase_map_defaults_are_frozen_dicts() -> None:
    """Empty frontend-phase detail maps must start as FrozenDict, not shared mutable dicts."""
    diagnostic = _diagnostic()
    row = _phase_row()
    surface = _surface()
    assert type(diagnostic.detail) is FrozenDict
    assert diagnostic.detail == FrozenDict()
    assert type(row.detail) is FrozenDict
    assert row.detail == FrozenDict()
    assert type(surface.detail) is FrozenDict
    assert surface.detail == FrozenDict()


def test_frontend_phase_maps_survive_caller_dict_mutation_after_construct() -> None:
    """Frontend-phase detail maps must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    diagnostic_detail: dict[str, object] = {"witness": "source", "nested": {"status": "open"}}
    row_detail: dict[str, object] = {"count": 1, "nested": {"status": "open"}}
    surface_detail: dict[str, object] = {"surface": "phase", "nested": {"status": "open"}}
    diagnostic = replace(_diagnostic(), detail=cast(Any, diagnostic_detail))
    row = replace(_phase_row(), detail=cast(Any, row_detail))
    surface = replace(_surface(), detail=cast(Any, surface_detail))
    expected_diagnostic = dict(diagnostic.detail)
    expected_row = dict(row.detail)
    expected_surface = dict(surface.detail)
    diagnostic_detail["witness"] = "mutated"
    cast(dict[str, object], diagnostic_detail["nested"])["status"] = "mutated"
    row_detail["count"] = 99
    cast(dict[str, object], row_detail["nested"])["status"] = "mutated"
    surface_detail["surface"] = "mutated"
    cast(dict[str, object], surface_detail["nested"])["status"] = "mutated"
    assert dict(diagnostic.detail) == expected_diagnostic
    assert dict(row.detail) == expected_row
    assert dict(surface.detail) == expected_surface
    assert isinstance(diagnostic.detail, FrozenDict)
    assert isinstance(row.detail, FrozenDict)
    assert isinstance(surface.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, diagnostic.detail)["blocked"] = 1
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, row.detail)["blocked"] = 1
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, surface.detail)["blocked"] = 1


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
    report_data = report.to_dict()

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


def _capability_profile(
    *,
    profile_id: str = "fi.historical-replay.v1",
    checked: bool = True,
) -> CapabilityProfile:
    return CapabilityProfile(
        jurisdiction="fi",
        capability_profile_id=profile_id,
        source_requirements=("canonical_farchive", "source_anchor"),
        source_languages=("fin", "swe"),
        expression_kinds=("native_fin", "native_swe"),
        deepest_qualified_waist="operation_account",
        supported_operation_families=("replace_node", "insert_node"),
        support_manifest_root="sha256:" + "a" * 64,
        state_origin=CapabilityStateOrigin.REPLAYED,
        availability=CapabilitySurfaceAvailability(
            analysis=True,
            dry_run=True,
            replay=True,
            checked=checked,
            pit=True,
            api=False,
            cli=True,
            viewer=True,
            export=True,
        ),
        coverage_denominator="two replay-owned historical operations",
        residual_policy="retain every unsupported or unqualified operation as a typed residual",
        qualification_artifact_id=("fi-r4b-2026-08-13" if checked else None),
        qualification_date=("2026-08-13" if checked else None),
        checker_level=cast(CapabilityCheckerLevel, "L2" if checked else "not_computed"),
        currentness_status=CapabilityCurrentnessStatus.HISTORICAL_ONLY,
        authority_status=CapabilityAuthorityStatus.CHECKED_NON_AUTHORITY,
        nonclaims=(
            "not_keeper_current",
            "not_publicly_authoritative",
            "not_entity_identity_complete",
        ),
    )


def test_capability_profile_registry_is_passive_and_permutation_stable() -> None:
    profile = _capability_profile()
    registry = CapabilityProfileRegistry(profiles=(profile,))
    assert profile.replay_authorized is False
    assert profile.authorizes_mutation is False
    assert registry.replay_authorized is False
    assert registry.authorizes_mutation is False
    assert registry.profile_for("fi", profile.capability_profile_id) == profile
    assert registry.recompute_registry_root() == registry.registry_root
    assert profile.recompute_profile_root() == profile.profile_root
    assert canonical_json_bytes(registry.to_canonical_dict())

    second = replace(profile, capability_profile_id="uk.effect-account.v1")
    forward = CapabilityProfileRegistry(profiles=(profile, second))
    reverse = CapabilityProfileRegistry(profiles=(second, profile))
    assert forward.registry_root == reverse.registry_root
    assert forward.to_canonical_dict() == reverse.to_canonical_dict()
    object.__setattr__(profile, "profile_root", "sha256:" + "b" * 64)
    with pytest.raises(CapabilityRegistryError, match="profile root"):
        profile.validate()


def test_capability_profile_registry_rejects_ambiguous_or_authorizing_shapes() -> None:
    profile = _capability_profile()
    with pytest.raises(CapabilityRegistryError, match="duplicate capability profile key"):
        CapabilityProfileRegistry(profiles=(profile, profile))
    with pytest.raises(CapabilityRegistryError, match="support_manifest_root"):
        replace(profile, support_manifest_root=None)
    with pytest.raises(CapabilityRegistryError, match="qualification artifact"):
        replace(profile, qualification_artifact_id=None, qualification_date=None, availability=CapabilitySurfaceAvailability(checked=True))
    with pytest.raises(CapabilityRegistryError, match="nonclaims"):
        replace(profile, nonclaims=())
    with pytest.raises(CapabilityRegistryError, match="duplicates"):
        replace(profile, source_languages=("fin", "fin"))
    with pytest.raises(CapabilityRegistryError, match="at least one profile"):
        CapabilityProfileRegistry(profiles=(), registry_scope="complete")


def test_capability_profile_registry_keeps_unchecked_profile_explicit() -> None:
    profile = _capability_profile(checked=False)
    assert profile.availability.checked is False
    assert profile.checker_level == "not_computed"
    assert profile.qualification_artifact_id is None
    assert profile.currentness_status is CapabilityCurrentnessStatus.HISTORICAL_ONLY


def test_frontend_phase_surface_keeps_valid_typed_metadata() -> None:
    surface = _surface()
    assert surface.authority_path == ("source_text", "ClauseAST")
    assert surface.phase_rows[0].input_artifacts == ("source_text",)
    assert surface.diagnostics[0].forbidden_shortcuts == ("drop_diagnostic",)
