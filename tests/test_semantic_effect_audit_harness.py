"""Smoke tests for the semantic effect-audit dashboard harness.

Joins specialized gate inventories per ``notes/LAWVM_PYTHON_ENFORCEMENT_SPEC.md``
§9 (day-one families + post-Packet1 curtains). Does not claim effect-audit
completeness or semantic purity. Runtime perturbations live in
``test_semantic_effect_audit_perturbations.py``.
"""

import json
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from scripts.inventory_semantic_effect_audit import (
    KNOWN_FAMILIES,
    SCHEMA_ID,
    SCHEMA_VERSION,
    EffectAuditHarnessError,
    build_effect_audit_dashboard,
    gate_exit_code,
    harness_gate_failures,
    main,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]

_PACKET1_JOINED = frozenset(
    {
        "decorator_caches",
        "manual_semantic_caches",
        "context_manager_suppress_cleanup",
        "class_pattern_profile",
        "third_party_object_protocols",
        "typeguard_predicates",
        "runtime_annotation",
    }
)
# Categorical-predicate gates have no baseline file.
_CATEGORICAL_GATES = frozenset({"decorator_caches", "manual_semantic_caches"})


@pytest.fixture(scope="module")
def real_dashboard() -> dict[str, object]:
    """One immutable repository dashboard for read-only consumer checks."""
    return build_effect_audit_dashboard(_REPO_ROOT)


class TestSemanticEffectAuditHarnessSmoke:
    def test_dashboard_schema_and_families(self) -> None:
        dashboard = build_effect_audit_dashboard(_REPO_ROOT)
        assert dashboard["schema_id"] == SCHEMA_ID
        assert dashboard["schema_version"] == SCHEMA_VERSION
        families = cast(dict[str, object], dashboard["families"])
        assert set(families) == KNOWN_FAMILIES
        assert _PACKET1_JOINED <= set(families)
        for name in KNOWN_FAMILIES:
            summary = cast(dict[str, object], families[name])
            assert summary["family"] == name
            assert "gate_status" in summary
            assert "hit_count" in summary
            assert "kind_counts" in summary
            assert "hard_zero_residual_count" in summary
            assert "hard_zero_hit_count" in summary
            assert "banked_open_count" in summary
            assert "unbanked_open_count" in summary

    def test_capability_gates_has_sub_families(self, real_dashboard) -> None:
        dashboard = real_dashboard
        capability = cast(dict[str, object], cast(dict[str, object], dashboard["families"])["capability_gates"])
        sub = capability.get("sub_families")
        assert isinstance(sub, dict)
        assert set(sub) == {"doc", "dunder", "parser"}
        for sub_gate in sub.values():
            assert isinstance(sub_gate, dict)
            assert "gate_status" in sub_gate
            assert "kind_counts" in sub_gate

    def test_packet1_families_report_baselines(self, real_dashboard) -> None:
        dashboard = real_dashboard
        families = cast(dict[str, object], dashboard["families"])
        for name in sorted(_PACKET1_JOINED):
            summary = cast(dict[str, object], families[name])
            if name not in _CATEGORICAL_GATES:
                assert summary["baseline_present"] is True
            assert summary["gate_status"] == "clear"

    def test_assert_harness_clear_on_real_repo(self, real_dashboard) -> None:
        dashboard = real_dashboard
        joined = cast(dict[str, object], dashboard["joined_summary"])
        assert joined["overall_gate_status"] == "clear"
        assert joined["family_count"] == len(KNOWN_FAMILIES)
        assert harness_gate_failures(dashboard) == []
        assert gate_exit_code(dashboard) == 0

    def test_cli_gate_json(self, capsys: pytest.CaptureFixture[str]) -> None:
        code = main(["--gate", "--json", "--root", str(_REPO_ROOT)])
        assert code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "clear"


class TestSemanticEffectAuditHarnessFailures:
    def test_unknown_dashboard_family_fails_loud(self, real_dashboard) -> None:
        dashboard = real_dashboard
        families = dict(cast(dict[str, object], dashboard["families"]))
        families["not_a_real_family"] = {
            "family": "not_a_real_family",
            "gate_status": "clear",
            "hit_count": 0,
            "kind_counts": {},
            "hard_zero_residual_count": 0,
            "hard_zero_hit_count": 0,
            "banked_open_count": 0,
            "unbanked_open_count": 0,
            "violations": [],
        }
        dashboard = {**dashboard, "families": families}
        failures = harness_gate_failures(dashboard)
        assert any("UNKNOWN dashboard family" in item for item in failures)
        assert gate_exit_code(dashboard) == 1

    def test_dashboard_parse_failure_residual_fails(self, real_dashboard) -> None:
        dashboard = real_dashboard
        dashboard = {
            **dashboard,
            "residuals": [
                {
                    "kind": "parse_failure",
                    "family": "aggregation",
                    "detail": "SyntaxError: invalid syntax",
                }
            ],
        }
        failures = harness_gate_failures(dashboard)
        assert any("parse_failure" in item for item in failures)
        assert gate_exit_code(dashboard) == 1

    def test_assert_harness_raises_on_injected_hard_zero(self, real_dashboard) -> None:
        dashboard = real_dashboard
        families = dict(cast(dict[str, object], dashboard["families"]))
        ambient = dict(cast(dict[str, object], families["ambient_effects"]))
        ambient["gate_status"] = "hard_zero_open"
        ambient["hard_zero_residual_count"] = 1
        ambient["violations"] = ["HARD parse_failure: lawvm.core.example boom"]
        families["ambient_effects"] = ambient
        dashboard = {**dashboard, "families": families}
        with pytest.raises(EffectAuditHarnessError, match="hard_zero_open"):
            if harness_gate_failures(dashboard):
                raise EffectAuditHarnessError(
                    "Semantic effect-audit harness failed:\n"
                    + "\n".join(harness_gate_failures(dashboard))
                )

    def test_builder_failure_marks_family_unavailable(self) -> None:
        with patch(
            "scripts.inventory_semantic_effect_audit._summarize_profile_assignment",
            side_effect=RuntimeError("synthetic builder blowup"),
        ):
            dashboard = build_effect_audit_dashboard(_REPO_ROOT)
        profile = cast(dict[str, object], cast(dict[str, object], dashboard["families"])["profile_assignment"])
        assert profile["gate_status"] == "unavailable"
        residuals = cast(list[dict[str, object]], dashboard["residuals"])
        assert any(row["kind"] == "builder_failure" for row in residuals)
        assert gate_exit_code(dashboard) == 1


class TestSemanticEffectAuditHarnessShardOwnership:
    def test_wired_to_core_discipline_gates(self) -> None:
        from scripts.test_shard import SHARD_PATTERNS, TOOLING_SHARD_PATHS

        assert "scripts/inventory_semantic_effect_audit.py" in TOOLING_SHARD_PATHS
        assert "core_discipline_gates" in TOOLING_SHARD_PATHS[
            "scripts/inventory_semantic_effect_audit.py"
        ]
        assert "test_semantic_effect_audit_harness.py" in SHARD_PATTERNS[
            "core_discipline_gates"
        ]
