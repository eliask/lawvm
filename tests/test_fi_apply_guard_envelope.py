"""A1 typed envelope closure around existing FI apply guard drills."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.fi_apply_guard_envelope import (
    ApplyGuardEnvelope,
    build_generated_view,
    load_envelopes,
    run_envelope,
)


def test_declared_envelopes_have_exact_registry_polarity() -> None:
    envelopes = load_envelopes()

    assert len(envelopes) == 3
    assert {envelope.phase for envelope in envelopes} == {"apply"}
    assert {envelope.family for envelope in envelopes} == {"per_op_apply_gate"}
    results = tuple(run_envelope(envelope) for envelope in envelopes)

    assert all(result.status == "pass" for result in results)
    registry_polarity = {
        row.finding_code: row.default_enforcement in ("hard_fail", "strict_fail")
        for row in build_generated_view().rows
    }
    assert {
        result.finding_code: result.registry_enforcement in ("hard_fail", "strict_fail")
        for result in results
    } == registry_polarity
    assert all(
        result.production_entrypoint
        == "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority"
        for result in results
    )


def test_envelope_rejects_unregistered_diagnostic() -> None:
    envelope = ApplyGuardEnvelope(
        finding_code="APPLY.NOT_REGISTERED",
        drill_function="drill_granularity_escalation_at_op_apply_lane",
        phase="apply",
        family="per_op_apply_gate",
        witness_class="synthetic",
        production_entrypoint=(
            "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority"
        ),
    )

    with pytest.raises(ValueError, match="unregistered finding"):
        run_envelope(envelope)


def test_envelope_manifest_is_not_a_replay_authorization() -> None:
    for envelope in load_envelopes():
        assert not hasattr(envelope, "replay_authorized")


def test_manifest_rejects_retired_hand_maintained_polarity(tmp_path: Path) -> None:
    """The v2 manifest cannot silently retain the deleted polarity field."""

    manifest = Path(__file__).resolve().parents[1] / "tests/data/fi_apply_guard_envelopes_v2.json"
    source = json.loads(manifest.read_text(encoding="utf-8"))
    source["entries"][0]["expected_blocking"] = True
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps(source), encoding="utf-8")

    with pytest.raises(ValueError, match="closed schema"):
        load_envelopes(stale)


def test_manifest_rejects_forged_authority_marker(tmp_path: Path) -> None:
    """An envelope projection cannot opt itself into an authority plane."""

    manifest = Path(__file__).resolve().parents[1] / "tests/data/fi_apply_guard_envelopes_v2.json"
    source = json.loads(manifest.read_text(encoding="utf-8"))
    source["authority"] = "replay_authorized"
    forged = tmp_path / "forged.json"
    forged.write_text(json.dumps(source), encoding="utf-8")

    with pytest.raises(ValueError, match="observation_only"):
        load_envelopes(forged)
