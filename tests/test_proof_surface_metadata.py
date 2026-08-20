"""Typed metadata invariants for proof-surface read models."""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.proof_surfaces import (
    ProofSurface,
    ProofSurfaceRow,
    proof_surface_from_evidence_report,
)

def _row() -> ProofSurfaceRow:
    return ProofSurfaceRow(
        row_id="row-1",
        subject_id="fi:2001/1234",
        row_kind="source_witness",
        proof_status="reported",
        source_refs=("source.xml",),
        authorization_ref="auth-1",
    )


def _surface() -> ProofSurface:
    return ProofSurface(
        surface_id="fi:proof:1",
        surface_kind="source_witness",
        jurisdiction="fi",
        claim_flags={
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
        rows=(_row(),),
    )


def test_proof_surface_row_rejects_untyped_direct_metadata() -> None:
    row = _row()

    with pytest.raises(TypeError, match="authorization_ref.*string"):
        replace(row, authorization_ref=cast(Any, 1))
    with pytest.raises(TypeError, match="source_refs.*tuple"):
        replace(row, source_refs=cast(Any, ["source.xml"]))
    with pytest.raises(TypeError, match="proof_refs.*strings"):
        replace(row, proof_refs=cast(Any, ("proof-1", 1)))
    with pytest.raises(TypeError, match=r"proof_surfaces\.row_detail_mapping"):
        replace(row, detail=cast(Any, {1: "malformed witness"}))


def test_proof_surface_wire_projection_rejects_unsupported_detail_values() -> None:
    row = replace(_row(), detail={"unsupported": object()})
    surface = replace(_surface(), summary={"unsupported": object()})

    with pytest.raises(TypeError, match=r"ProofSurfaceRow\.detail\.unsupported"):
        row.to_dict()
    with pytest.raises(TypeError, match=r"ProofSurface\.summary\.unsupported"):
        surface.to_dict()


def test_proof_surface_row_rejects_blank_reference_entries() -> None:
    row = _row()

    with pytest.raises(ValueError, match=r"proof_surfaces\.reference_sequence"):
        replace(row, proof_refs=cast(Any, ("  ",)))


def test_proof_surface_rejects_untyped_direct_metadata() -> None:
    surface = _surface()

    with pytest.raises(TypeError, match="profile_id.*string"):
        replace(surface, profile_id=cast(Any, 1))
    with pytest.raises(TypeError, match="claim_flags.*boolean"):
        replace(
            surface,
            claim_flags={
                "replay_claims": "false",
                "canonical_effect_claims": False,
                "candidate_effect_claims": False,
                "dry_run_claims": False,
                "agreement_claims": False,
            },
        )
    with pytest.raises(TypeError, match="rows.*tuple"):
        replace(surface, rows=cast(Any, [_row()]))
    with pytest.raises(TypeError, match=r"proof_surfaces\.summary_mapping"):
        replace(surface, summary=cast(Any, {1: "malformed witness"}))


def test_proof_surface_keeps_empty_optional_metadata_typed() -> None:
    row = replace(_row(), authorization_ref="", frontier_ref="")
    surface = replace(
        _surface(),
        source_bundle_hash="",
        profile_id="",
        graph_snapshot_hash="",
        generated_at="",
    )

    assert row.authorization_ref == ""
    assert row.frontier_ref == ""
    assert surface.profile_id == ""


def test_proof_surface_projection_rejects_malformed_source_witness_sequence() -> None:
    report = {
        "jurisdiction": "fi",
        "report_kind": "test_report",
        "rows": [{"row_id": "row-1", "source_witnesses": {"artifact_id": "a"}}],
    }

    with pytest.raises(TypeError, match=r"proof_surfaces\.source_witness_sequence"):
        proof_surface_from_evidence_report(cast(Any, report))


def test_proof_surface_projection_rejects_dropped_source_witness_entry() -> None:
    report = {
        "jurisdiction": "fi",
        "report_kind": "test_report",
        "rows": [
            {
                "row_id": "row-1",
                "source_witnesses": [{"artifact_id": "a"}, "malformed"],
            }
        ],
    }

    with pytest.raises(TypeError, match=r"source_witnesses\[1\].*proof_surfaces\.source_witness_sequence"):
        proof_surface_from_evidence_report(cast(Any, report))


def test_proof_surface_projection_rejects_untyped_row_identifiers() -> None:
    base = {
        "jurisdiction": "fi",
        "report_kind": "test_report",
        "rows": [{"row_id": "row-1"}],
    }
    for field_name, value in (
        ("status", 1),
        ("authorization_ref", object()),
        ("frontier_ref", 2),
        ("candidate_set_kind", 3),
    ):
        with pytest.raises(TypeError, match=r"proof_surfaces\.row_string"):
            proof_surface_from_evidence_report(
                cast(Any, {**base, "rows": [{"row_id": "row-1", field_name: value}]}),
            )

    with pytest.raises(ValueError, match=r"proof_surfaces\.row_string"):
        proof_surface_from_evidence_report(
            cast(Any, {**base, "rows": [{"row_id": "row-1", "status": "  "}]}),
        )


def test_proof_surface_projection_rejects_untyped_profile_filter() -> None:
    report = {
        "jurisdiction": "fi",
        "report_kind": "test_report",
        "filters": {"profile": 42},
        "rows": [{"row_id": "row-1"}],
    }

    with pytest.raises(TypeError, match=r"proof_surfaces\.filter_string"):
        proof_surface_from_evidence_report(cast(Any, report))


def test_proof_surface_projection_preserves_typed_profile_filter() -> None:
    report = {
        "jurisdiction": "fi",
        "report_kind": "test_report",
        "filters": {"profile": "strict"},
        "rows": [{"row_id": "row-1"}],
    }

    surface = proof_surface_from_evidence_report(cast(Any, report))

    assert surface.profile_id == "strict"


def test_proof_surface_projection_rejects_untyped_nested_witness_identifiers() -> None:
    report = {
        "jurisdiction": "fi",
        "report_kind": "test_report",
        "rows": [
            {
                "row_id": "row-1",
                "surface": "source_witness",
                "source_witnesses": [{"artifact_id": 1}],
            }
        ],
    }

    with pytest.raises(TypeError, match=r"proof_surfaces\.row_string"):
        proof_surface_from_evidence_report(cast(Any, report))


def test_proof_surface_map_defaults_are_frozen_dicts() -> None:
    """Empty proof-surface maps must start as FrozenDict, not shared mutable dicts."""
    row = ProofSurfaceRow(
        row_id="row-1",
        subject_id="fi:2001/1234",
        row_kind="source_witness",
        proof_status="reported",
    )
    surface = ProofSurface(
        surface_id="fi:proof:defaults",
        surface_kind="source_witness",
        jurisdiction="fi",
        rows=(row,),
    )
    assert type(row.detail) is FrozenDict
    assert row.detail == FrozenDict()
    assert type(surface.claim_flags) is FrozenDict
    assert surface.claim_flags == FrozenDict(
        {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        }
    )
    assert type(surface.summary) is FrozenDict
    assert surface.summary == FrozenDict()


def test_proof_surface_maps_survive_caller_dict_mutation_after_construct() -> None:
    """Proof-surface maps must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    detail: dict[str, object] = {"witness": "source"}
    claim_flags: dict[str, object] = {
        "replay_claims": False,
        "canonical_effect_claims": False,
        "candidate_effect_claims": False,
        "dry_run_claims": False,
        "agreement_claims": False,
    }
    summary: dict[str, object] = {"count": 1, "nested": {"status": "open"}}
    row = ProofSurfaceRow(
        row_id="row-1",
        subject_id="fi:2001/1234",
        row_kind="source_witness",
        proof_status="reported",
        detail=cast(Any, detail),
    )
    surface = ProofSurface(
        surface_id="fi:proof:1",
        surface_kind="source_witness",
        jurisdiction="fi",
        claim_flags=cast(Any, claim_flags),
        summary=cast(Any, summary),
        rows=(row,),
    )
    expected_detail = dict(row.detail)
    expected_flags = dict(surface.claim_flags)
    expected_summary = dict(surface.summary)
    detail["witness"] = "mutated"
    detail["injected"] = True
    claim_flags["replay_claims"] = True
    claim_flags["injected"] = True
    summary["count"] = 99
    cast(dict[str, object], summary["nested"])["status"] = "mutated"
    assert dict(row.detail) == expected_detail
    assert dict(surface.claim_flags) == expected_flags
    assert dict(surface.summary) == expected_summary
    assert isinstance(row.detail, FrozenDict)
    assert isinstance(surface.claim_flags, FrozenDict)
    assert isinstance(surface.summary, FrozenDict)


def test_proof_surface_map_direct_assignment_is_blocked() -> None:
    row = replace(_row(), detail={"witness": "source"})
    surface = replace(
        _surface(),
        summary={"count": 1},
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, row.detail)["witness"] = "mutated"
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, surface.summary)["count"] = 2
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, surface.claim_flags)["replay_claims"] = True
