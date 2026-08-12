"""Contract tests for the observation-only FI apply-guard mutation campaign."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.fi_apply_guard_mutation_runner import (
    KERNEL,
    _MUTANTS,
    MutationSpecificationError,
)


_ROOT = Path(__file__).resolve().parents[1]
_RUN_PATH = _ROOT / "tests/data/fi_apply_guard_mutation_run_v1.json"


def test_apply_guard_mutation_patches_have_one_exact_anchor() -> None:
    source = (_ROOT / KERNEL).read_text(encoding="utf-8")
    for mutant in _MUTANTS:
        assert source.count(mutant.patch.anchor) == 1
        assert mutant.patch.apply(source) != source
    with pytest.raises(MutationSpecificationError, match="found 0"):
        _MUTANTS[0].patch.apply("no apply anchor")


def test_saved_apply_guard_campaign_records_unique_kills() -> None:
    saved_text = _RUN_PATH.read_text(encoding="utf-8")
    assert "/" + "home" + "/" not in saved_text
    assert "/" + "Users" + "/" not in saved_text
    report = json.loads(saved_text)
    assert report["schema_id"] == "lawvm.fi.apply_guard_semantic_mutation_run"
    assert report["schema_version"] == 1
    assert report["authority"] == "observation_only"
    assert report["kernel"] == str(KERNEL)
    assert report["kernel_source_sha256"] == hashlib.sha256(
        (_ROOT / KERNEL).read_bytes()
    ).hexdigest()
    assert report["mutant_count"] == 3
    assert report["designated_status_counts"] == {
        "infrastructure_error": 0,
        "killed": 3,
        "survived": 0,
    }
    assert report["unique_kill_count"] == 3
    assert report["unique_kill_status"] == "measured"
    assert report["manual_frontier_rows"] == []
    assert all(mutant["designated_kill"] for mutant in report["mutants"])
    assert all(mutant["uniquely_killed"] for mutant in report["mutants"])
