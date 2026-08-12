"""A2 observation-only inventory of rule restatement surfaces."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.inventory_rule_restatements import (
    CANONICAL_OWNER,
    DEFAULT_FINDING_CODES,
    GeneratedRuleView,
    SURFACE_PROBES,
    SurfaceProbe,
    build_generated_view,
    build_inventory,
    measure_surface,
)
from tests.fi_apply_guard_envelope import load_envelopes
from tests.test_fi_guard_liveness import (
    EXTRA_SURFACE_FIRE_DRILLS,
    FIRE_DRILLS,
    OBSERVATION_FIRE_DRILLS,
    SECONDARY_FIRE_DRILLS,
)

from lawvm.core.observation_registry import FINDING_REGISTRY
from lawvm.tools.certificate_bundle import (
    PROFILE_ID,
    build_diagnostic_registry_rows,
    build_disposition_matrix,
)
from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS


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
    generated_rows = {
        row.finding_code: row for row in build_generated_view().rows
    }
    for envelope in load_envelopes():
        spec = FINDING_REGISTRY.get(envelope.finding_code)
        assert spec is not None
        row = generated_rows[envelope.finding_code]
        assert envelope.finding_code in matrix
        expected = (
            "blocks"
            if row.default_enforcement in {"hard_fail", "strict_fail"}
            else "permits"
        )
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


def test_a2_generated_view_codec_round_trip_is_strict() -> None:
    """The observation projection has a closed, lossless transport codec."""

    view = build_generated_view()
    encoded = json.dumps(view.to_jsonable(), ensure_ascii=True, sort_keys=True)
    decoded = json.loads(encoded)

    assert type(decoded) is dict
    assert GeneratedRuleView.from_jsonable(decoded) == view

    forged = dict(view.to_jsonable())
    forged["replay_authorized"] = True
    with pytest.raises(ValueError, match="closed schema"):
        GeneratedRuleView.from_jsonable(forged)


def test_a2_generated_view_strict_disposition_parity() -> None:
    """Generated rows agree with both live disposition and registry views."""

    view = build_generated_view()
    matrix = build_disposition_matrix({})
    registry_rows = {
        row["code"]: row for row in build_diagnostic_registry_rows({})
    }
    for row in view.rows:
        assert row.finding_code in registry_rows
        assert registry_rows[row.finding_code]["role"] == row.role
        assert registry_rows[row.finding_code]["profile_disposition"] == matrix[
            row.finding_code
        ]


def test_a2_generated_view_production_liveness_parity() -> None:
    """Every generated FI code has a real production-path witness."""

    live_codes = (
        set(FIRE_DRILLS)
        | set(SECONDARY_FIRE_DRILLS)
        | set(EXTRA_SURFACE_FIRE_DRILLS)
        | set(OBSERVATION_FIRE_DRILLS)
    )
    assert set(build_generated_view().finding_codes) <= live_codes


def test_a2_generated_view_shard_ownership_parity() -> None:
    """The codec/projection and its liveness tests remain in owned shards."""

    assert "scripts/inventory_rule_restatements.py" in TOOLING_SHARD_PATHS
    assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
        "scripts/inventory_rule_restatements.py"
    ]
    assert "test_inventory_rule_restatements.py" in SHARD_PATTERNS[
        "core_discipline_gates"
    ]
    assert "test_fi_guard_liveness.py" in SHARD_PATTERNS["finland_replay_rules"]
