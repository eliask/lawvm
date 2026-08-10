"""Focused API tests for mixed family/regime projection artifacts."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from lawvm.api.app import create_app
from lawvm.api.service import (
    LocalService,
    LocalServiceConfig,
    TransitionGraphCatalogError,
)
from tests.api_support import make_synthetic_family_db, make_transition_dir


def _write_regime_graph(path: Path, *, regime_id: str = "fi:branching-regime") -> None:
    payload = {
        "schema": "lawvm.regime_transition_graph.v1",
        "artifact_kind": "regime_history",
        "regime_id": regime_id,
        "title": "Branching regime",
        "works": [
            {
                "work_id": "10/2000",
                "title": "Old act",
                "jurisdiction": "fi",
                "language": "fi",
                "artifact": "10-2000.db",
                "effective_from": None,
                "effective_until": None,
                "aliases": ["2000/10"],
            },
            {
                "work_id": "20/2020",
                "title": "New act",
                "jurisdiction": "fi",
                "language": "fi",
                "artifact": "20-2020.db",
                "effective_from": "2020-01-01",
                "effective_until": None,
                "aliases": ["2020/20"],
            },
        ],
        "transitions": [
            {
                "transition_id": "transition:old-to-new",
                "predecessor_work_ids": ["10/2000"],
                "successor_work_ids": ["20/2020"],
                "effective_from": "2020-01-01",
                "disposition": "source_explicit",
                "witness_ids": ["witness:boundary"],
                "witness_text": "The old act is repealed and the new act commences.",
                "rule_id": "test.regime.boundary",
                "effects": [
                    {
                        "effect_id": "effect:repeal-old-section",
                        "transition_id": "transition:old-to-new",
                        "effect": "work_repeal",
                        "source_subjects": [
                            {"work_id": "10/2000", "role": "repealed", "address": None}
                        ],
                        "target_subjects": [],
                        "valid_from": "2020-01-01",
                        "effective_until": None,
                        "disposition": "source_explicit",
                        "rule_id": "test.regime.repeal",
                        "witness_ids": ["witness:repeal"],
                        "claim": {
                            "maximum_axis": "normative",
                            "excluded_axes": ["identity"],
                        },
                        "scope": "predecessor_work",
                    },
                    {
                        "effect_id": "effect:savings",
                        "transition_id": "transition:old-to-new",
                        "effect": "savings_rule",
                        "source_subjects": [
                            {"work_id": "10/2000", "role": "saved", "address": "section:2"}
                        ],
                        "target_subjects": [
                            {"work_id": "20/2020", "role": "governing", "address": "section:8"}
                        ],
                        "valid_from": "2020-01-01",
                        "effective_until": "2022-01-01",
                        "disposition": "reviewed",
                        "rule_id": "test.regime.savings",
                        "witness_ids": ["witness:savings"],
                        "claim": {
                            "maximum_axis": "legacy_effect",
                            "excluded_axes": ["identity"],
                        },
                        "scope": "pending_matters",
                    },
                ],
                "comparison": None,
            }
        ],
        "residuals": [{"code": "manual_frontier", "detail": "one saved class is unresolved"}],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_mixed_catalog_exposes_regime_json_queries_without_identity_promotion(
    tmp_path: Path,
) -> None:
    directory = make_transition_dir(tmp_path)
    make_synthetic_family_db(directory / "family.db")
    _write_regime_graph(directory / "branching.regime.json")
    service = LocalService(LocalServiceConfig(transition_dir=directory))

    exports = service.exports().artifacts
    assert {artifact.kind for artifact in exports} == {
        "transition_graph",
        "statute_family_graph",
        "regime_graph",
    }
    regime_export = next(artifact for artifact in exports if artifact.kind == "regime_graph")
    assert regime_export.media_type == "application/json"
    assert regime_export.jurisdiction == "fi"
    assert regime_export.segment_ids == ("10/2000", "20/2020")
    assert regime_export.default_segment_id == "10/2000"
    assert regime_export.aliases == ("2000/10", "2020/20")
    family_export = next(artifact for artifact in exports if artifact.kind == "statute_family_graph")
    assert family_export.segment_ids == ("segment:1/2000", "segment:2/2020")
    family_effect = service.regime_effects(family_export.export_id).effects[0]
    assert family_effect.disposition == "accepted_projection"
    assert family_effect.source_work_ids == ("1/2000",)
    assert family_effect.target_work_ids == ()
    assert family_effect.evidence_refs == ("witness:repeal", "section:200")

    transitions = service.regime_transitions(regime_export.export_id)
    assert transitions.transitions[0].predecessor_work_ids == ("10/2000",)
    effects = service.regime_effects(regime_export.export_id).effects
    savings = next(effect for effect in effects if effect.effect == "savings_rule")
    assert savings.source_subjects[0].address == "section:2"
    assert savings.target_subjects[0].address == "section:8"
    assert savings.claim_maximum_axis == "legacy_effect"
    assert savings.claim_excluded_axes == ("identity",)

    dated = service.regime_at_date(regime_export.export_id, "2021-01-01")
    assert dated.primary_work_ids == ("20/2020",)
    assert dated.legacy_relevant_work_ids == ("10/2000",)
    assert dated.active_effect_ids == ("effect:repeal-old-section", "effect:savings")
    assert dated.residuals[0].startswith("manual_frontier:")

    lineage = service.regime_component_lineage(
        regime_export.export_id,
        work_id="10/2000",
        address="section:2",
        limit=10,
    )
    assert len(lineage.rows) == 1
    assert lineage.rows[0].relation_kind == "savings_rule"
    assert lineage.rows[0].replay_authorized is False
    # Effect subjects do not become provision identity correspondence.
    assert service.regime_correspondence(
        regime_export.export_id, boundary_id=None, limit=10
    ).rows == ()


def test_regime_routes_registered_and_descriptor_is_release_stable(
    tmp_path: Path,
) -> None:
    directory = make_transition_dir(tmp_path)
    _write_regime_graph(directory / "branching.regime.json")
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    export = next(artifact for artifact in service.exports().artifacts if artifact.kind == "regime_graph")
    app = create_app(service)
    route_paths = {route.path for route in app.routes}
    assert "/v1/regimes/{regime_id}/transitions" in route_paths
    assert "/v1/regimes/{regime_id}/component-lineage" in route_paths
    assert "/v1/regimes/{regime_id}/correspondence" in route_paths
    assert "/v1/regimes/{regime_id}/at-date" in route_paths
    assert export.media_type == "application/json"
    assert service.current_release().release_id == "dev"
    assert service.exports().artifacts == service.exports().artifacts
    assert service.export_file(export.export_id).read_bytes() == (
        directory / "branching.regime.json"
    ).read_bytes()


def test_json_scoped_work_repeal_does_not_end_predecessor(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    path = directory / "scoped.regime.json"
    _write_regime_graph(path, regime_id="fi:scoped-repeal")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["transitions"][0]["effects"][0]["source_subjects"][0]["address"] = "section:1"
    path.write_text(json.dumps(payload), encoding="utf-8")

    service = LocalService(LocalServiceConfig(transition_dir=directory))
    dated = service.regime_at_date("fi:scoped-repeal", "2021-01-01")
    assert dated.primary_work_ids == ("10/2000", "20/2020")


def test_many_endpoint_comparison_keeps_one_assertion_and_conserves_accounts(
    tmp_path: Path,
) -> None:
    directory = make_transition_dir(tmp_path)
    path = directory / "merge.regime.json"
    _write_regime_graph(path, regime_id="fi:merge-regime")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["works"].insert(
        1,
        {
            "work_id": "11/2000",
            "title": "Parallel old act",
            "jurisdiction": "fi",
            "language": "fi",
            "artifact": "11-2000.db",
            "effective_from": None,
            "effective_until": None,
            "aliases": ["2000/11"],
        },
    )
    transition = payload["transitions"][0]
    transition["predecessor_work_ids"] = ["10/2000", "11/2000"]
    transition["comparison"] = {
        "transition_id": "transition:old-to-new",
        "comparison_profile": "test.cross_work.v1",
        "predecessor_snapshot_date": "2019-12-31",
        "successor_snapshot_date": "2020-01-01",
        "predecessor_account": {
            "total": 2, "observed": 1, "accepted": 0, "candidate": 1,
            "ambiguous": 0, "unmapped": 0, "blocked": 0, "out_of_scope": 0,
        },
        "successor_account": {
            "total": 1, "observed": 0, "accepted": 0, "candidate": 1,
            "ambiguous": 0, "unmapped": 0, "blocked": 0, "out_of_scope": 0,
        },
        "assertions": [
            {
                "assertion_id": "assertion:merge",
                "predecessor_components": [
                    {"work_id": "10/2000", "address": "section:3", "snapshot_date": "2019-12-31"},
                    {"work_id": "11/2000", "address": "section:4", "snapshot_date": "2019-12-31"},
                ],
                "successor_components": [
                    {"work_id": "20/2020", "address": "section:9", "snapshot_date": "2020-01-01"}
                ],
                "claim_axis": "textual",
                "relation_kind": "many_to_one_text_candidate",
                "disposition": "candidate",
                "basis_records": [
                    {"kind": "text_similarity", "value": "normalized text", "score": 0.8}
                ],
                "evidence_refs": ["comparison:test"],
                "ranking_score": 0.8,
                "claim": {"maximum_axis": "textual", "excluded_axes": ["identity"]},
            }
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")

    service = LocalService(LocalServiceConfig(transition_dir=directory))
    result = service.regime_correspondence("fi:merge-regime", boundary_id=None, limit=10)
    assert len(result.rows) == 1
    row = result.rows[0]
    assert len(row.predecessor_components) == 2
    assert len(row.successor_components) == 1
    assert row.predecessor_address is None
    assert row.status == "candidate"
    assert row.claim_maximum_axis == "textual"
    assert row.claim_excluded_axes == ("identity",)
    assert result.accounts[0].predecessor_total == 2
    assert result.accounts[0].predecessor_accounted == 2

    lineage = service.regime_component_lineage(
        "fi:merge-regime", work_id="11/2000", address="section:4", limit=10
    )
    assertion = next(row for row in lineage.rows if row.lineage_id == "assertion:merge")
    assert len(assertion.predecessor_components) == 2
    assert assertion.replay_authorized is False


def test_candidate_transition_cannot_activate_successor_or_effects(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    path = directory / "candidate.regime.json"
    _write_regime_graph(path, regime_id="fi:candidate-regime")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["transitions"][0]["disposition"] = "candidate"
    path.write_text(json.dumps(payload), encoding="utf-8")

    service = LocalService(LocalServiceConfig(transition_dir=directory))
    dated = service.regime_at_date("fi:candidate-regime", "2021-01-01")
    assert dated.primary_work_ids == ("10/2000",)
    assert dated.active_effect_ids == ()
    assert any(row.startswith("successor_not_admitted:") for row in dated.residuals)
    assert any(row.startswith("transition_not_authoritative:") for row in dated.residuals)


@pytest.mark.parametrize("corruption", ["segment_manifest", "effect_account", "unwitnessed_close"])
def test_family_catalog_rejects_integrity_breaks(tmp_path: Path, corruption: str) -> None:
    directory = tmp_path / "artifacts"
    directory.mkdir()
    path = directory / "family.db"
    make_synthetic_family_db(path)
    conn = sqlite3.connect(path)
    if corruption == "segment_manifest":
        conn.execute("DELETE FROM meta WHERE key = 'family_segments'")
    elif corruption == "effect_account":
        conn.execute("UPDATE family_boundaries SET effects_json = '[]'")
    else:
        conn.execute(
            "UPDATE family_segments SET effective_to = '2019-01-01' WHERE segment_id = 'segment:1/2000'"
        )
    conn.commit()
    conn.close()

    with pytest.raises(TransitionGraphCatalogError):
        LocalService(LocalServiceConfig(transition_dir=directory))
