from __future__ import annotations

from jurisdiction_starter.p5_runtime_scaffold import StarterP5SourceUnit
from lawvm.poland.starter import FRONTEND_ID, build_blocked_clause_surface


def test_poland_clause_surface_stays_blocked_and_non_claiming() -> None:
    artifact = build_blocked_clause_surface(
        run_id="poland-test-run",
        source_id="DU/2020/1280",
        base_id="DU/2017/1591",
        source_units=(
            StarterP5SourceUnit(
                source_artifact_id="DU/2020/1280",
                source_unit_id="art-1",
                source_locator="fixture://poland/DU/2020/1280/art-1",
                raw_text="Art. 1 zmienia ustawę ...",
            ),
        ),
    )

    assert FRONTEND_ID == "poland"
    assert artifact.clause_surface["status"] == "blocked"
    assert artifact.evidence_pack_summary["claim_summary"]["operation_effect_rows"] == 0
    assert artifact.evidence_pack_summary["claim_summary"]["replay_attempts"] == 0
    assert artifact.findings[0]["rule_id"].startswith("poland.")
