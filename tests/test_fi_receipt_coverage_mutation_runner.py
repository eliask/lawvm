"""Contract tests for the FI receipt/coverage mutation account."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.fi_receipt_coverage_mutation_runner import (
    KERNEL,
    _MUTANTS,
    _WITNESS_SELECTORS,
    MutationSpecificationError,
)


_ROOT = Path(__file__).resolve().parents[1]
_RUN_PATH = _ROOT / "tests/data/fi_receipt_coverage_mutation_run_v1.json"


def test_receipt_coverage_mutants_have_one_exact_anchor_each() -> None:
    source = (_ROOT / KERNEL).read_text(encoding="utf-8")
    assert len(_MUTANTS) == 2
    for mutant in _MUTANTS:
        assert source.count(mutant.patch.anchor) == 1
        assert mutant.patch.apply(source) != source
        with pytest.raises(MutationSpecificationError, match="found 0"):
            mutant.patch.apply("no receipt or coverage anchor")


def test_saved_receipt_coverage_campaign_records_two_unique_kills() -> None:
    saved_text = _RUN_PATH.read_text(encoding="utf-8")
    home_marker = "/" + "home" + "/"
    users_marker = "/" + "Users" + "/"
    assert home_marker not in saved_text
    assert users_marker not in saved_text
    report = json.loads(saved_text)

    assert report["schema_id"] == (
        "lawvm.fi.receipt_coverage_semantic_mutation_run"
    )
    assert report["schema_version"] == 1
    assert report["authority"] == "observation_only"
    assert report["kernel"] == str(KERNEL)
    assert report["kernel_source_sha256"] == hashlib.sha256(
        (_ROOT / KERNEL).read_bytes()
    ).hexdigest()
    assert report["baseline"] == {
        "status": "passed",
        "selectors": list(_WITNESS_SELECTORS),
    }
    assert report["mutant_count"] == 2
    assert report["designated_status_counts"] == {
        "infrastructure_error": 0,
        "killed": 2,
        "survived": 0,
    }
    assert report["unique_kill_count"] == 2
    assert report["unique_kill_status"] == "measured"
    assert report["manual_frontier_rows"] == []
    assert {
        item["mutant_id"] for item in report["mutants"]
    } == {"fi_he_missing_receipt", "fi_he_missing_coverage"}
    assert all(
        item["designated_kill"] and item["uniquely_killed"]
        for item in report["mutants"]
    )
    assert all(
        item["killed_by"]
        == [
            "tests/test_fi_receipt_coverage_mutation_witness.py::"
            "test_staged_apply_receipt_and_coverage_are_both_total"
        ]
        for item in report["mutants"]
    )
