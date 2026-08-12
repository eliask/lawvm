"""Contract tests for the saved FI E2 semantic-mutation campaign."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.fi_semantic_mutation_runner import (
    KERNEL,
    MutationSpecificationError,
    SourcePatch,
    _apply,
    semantic_mutants,
    witness_selectors,
)


_ROOT = Path(__file__).resolve().parents[1]
_RUN_PATH = _ROOT / "tests/data/fi_semantic_mutation_run_v1.json"
_MATRIX_PATH = _ROOT / "tests/data/fi_semantic_mutation_matrix_v1.json"


def test_source_patch_requires_one_exact_anchor() -> None:
    patch = SourcePatch("test.rule", "anchor", "replacement")

    with pytest.raises(MutationSpecificationError, match="found 0"):
        patch.apply("without the marker")
    with pytest.raises(MutationSpecificationError, match="found 2"):
        patch.apply("anchor and anchor")


def test_declared_mutants_compile_and_have_distinct_witnesses() -> None:
    source = (_ROOT / KERNEL).read_text(encoding="utf-8")
    mutants = semantic_mutants()

    assert len(mutants) == 7
    assert len({item.mutant_id for item in mutants}) == len(mutants)
    assert len({item.matrix_row_id for item in mutants}) == len(mutants)
    assert len(witness_selectors()) == len(mutants)

    for mutant in mutants:
        patched = _apply(source, mutant)
        assert patched != source
        assert all(patch.rule_id.startswith("fi.semantic_mutant.") for patch in mutant.patches)


def test_saved_campaign_is_observation_only_and_uniquely_killed() -> None:
    report = json.loads(_RUN_PATH.read_text(encoding="utf-8"))
    matrix = json.loads(_MATRIX_PATH.read_text(encoding="utf-8"))
    measured_rows = {
        row["mutant_id"]: row["witness_test_id"]
        for row in matrix["rows"]
        if row["classification"] == "killed"
        and row["mutant_id"]
        not in {
            "fi_he_sibling_drop",
            "fi_he_precedence_reversal",
            "fi_he_missing_receipt_or_coverage",
        }
    }

    assert report["schema_id"] == "lawvm.fi.semantic_mutation_run"
    assert report["schema_version"] == 1
    assert report["authority"] == "observation_only"
    assert report["kernel"] == str(KERNEL)
    assert report["kernel_source_sha256"] == hashlib.sha256(
        (_ROOT / KERNEL).read_bytes()
    ).hexdigest()
    assert report["mutant_count"] == 7
    assert report["designated_status_counts"] == {
        "infrastructure_error": 0,
        "killed": 7,
        "survived": 0,
    }
    assert report["unique_kill_count"] == 7
    assert report["unique_kill_status"] == "measured"
    assert {
        item["matrix_row_id"] for item in report["mutants"]
    } == set(measured_rows)
    assert all(
        item["designated_selector"] == measured_rows[item["matrix_row_id"]]
        for item in report["mutants"]
    )
    assert report["manual_frontier_rows"] == [
        "fi_he_sibling_drop",
        "fi_he_precedence_reversal",
        "fi_he_missing_receipt_or_coverage",
    ]
    assert all(
        item["designated_kill"] and item["uniquely_killed"]
        for item in report["mutants"]
    )
    saved_text = _RUN_PATH.read_text(encoding="utf-8")
    home_marker = "/" + "home" + "/"
    users_marker = "/" + "Users" + "/"
    assert home_marker not in saved_text
    assert users_marker not in saved_text
