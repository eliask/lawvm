"""A2 observation-only inventory of rule restatement surfaces."""
from __future__ import annotations

from pathlib import Path

import pytest

from scripts.inventory_rule_restatements import (
    CANONICAL_OWNER,
    DEFAULT_FINDING_CODES,
    SURFACE_PROBES,
    SurfaceProbe,
    build_generated_view,
    build_inventory,
    measure_surface,
)
from tests.fi_apply_guard_envelope import load_envelopes

from lawvm.core.observation_registry import FINDING_REGISTRY
from lawvm.tools.certificate_bundle import PROFILE_ID, build_disposition_matrix


_REPO_ROOT = Path(__file__).resolve().parents[1]


def test_a2_inventory_selects_existing_canonical_owner() -> None:
    inventory = build_inventory(repo_root=_REPO_ROOT)

    assert inventory.authority == "observation_only"
    assert inventory.canonical_owner == CANONICAL_OWNER
    assert inventory.finding_codes == DEFAULT_FINDING_CODES
    assert {surface.category for surface in inventory.surfaces} == {
        probe.category for probe in SURFACE_PROBES
    }
    assert all(surface.status == "measured" for surface in inventory.surfaces)
    assert all(surface.role != "canonical_owner" or surface.category == "registration" for surface in inventory.surfaces)


def test_a2_inventory_keeps_projection_and_authority_separate() -> None:
    inventory = build_inventory(repo_root=_REPO_ROOT)
    projected = inventory.to_jsonable()

    assert projected["authority"] == "observation_only"
    assert projected["canonical_owner"] == CANONICAL_OWNER
    assert "replay_authorized" not in projected
    surface_rows = projected["surfaces"]
    assert isinstance(surface_rows, list)
    assert all(
        "replay_authorized" not in surface
        for surface in surface_rows
        if isinstance(surface, dict)
    )


def test_a2_missing_probe_anchor_is_typed_residual(tmp_path: Path) -> None:
    probe = SurfaceProbe(
        category="documentation",
        path="missing.md",
        anchor="FINDING_REGISTRY",
        role="normative_documentation",
        source_reason="synthetic missing-anchor witness",
    )
    (tmp_path / "missing.md").write_text("unrelated text\n", encoding="utf-8")

    surface = measure_surface(tmp_path, DEFAULT_FINDING_CODES[0], probe)

    assert surface.status == "not_measured"
    assert surface.line is None
    assert surface.reason is not None


def test_a2_unknown_code_fails_loudly() -> None:
    with pytest.raises(ValueError, match="absent from"):
        build_inventory(repo_root=_REPO_ROOT, finding_codes=("APPLY.NOT_REGISTERED",))


def test_a2_derived_disposition_matches_the_canonical_registry() -> None:
    """The existing certificate view must derive, never restate, rule meaning."""

    matrix = build_disposition_matrix({})
    for envelope in load_envelopes():
        spec = FINDING_REGISTRY.get(envelope.finding_code)
        assert spec is not None
        assert envelope.finding_code in matrix
        expected = "blocks" if envelope.expected_blocking else "permits"
        assert matrix[envelope.finding_code][PROFILE_ID] == expected
        assert spec.default_enforcement in {"hard_fail", "strict_fail", "warn", "info"}


def test_a2_generated_view_is_exact_registry_projection() -> None:
    """The generated view is a mechanical projection, not a second owner."""

    view = build_generated_view()
    projected = view.to_jsonable()

    assert view.generated is True
    assert view.authority == "observation_only"
    assert view.canonical_owner == CANONICAL_OWNER
    assert projected["generated"] is True
    assert "replay_authorized" not in projected
    assert projected["finding_codes"] == list(DEFAULT_FINDING_CODES)
    rows = projected["rows"]
    assert isinstance(rows, list)
    assert {row["finding_code"] for row in rows if isinstance(row, dict)} == set(
        DEFAULT_FINDING_CODES
    )
    for row in view.rows:
        spec = FINDING_REGISTRY[row.finding_code]
        assert row.phase == spec.phase
        assert row.family == spec.family
        assert row.default_enforcement == spec.default_enforcement
        assert row.owner == spec.owner
        assert row.proof_categories == spec.proof_categories
        assert row.role == spec.role
