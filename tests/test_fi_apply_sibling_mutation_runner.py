"""Contract tests for the FI apply-side sibling-drop campaign."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.fi_apply_sibling_mutation_runner import (
    KERNEL,
    _DESIGNATED_SELECTOR,
    _PATCH_SIBLING_DROP,
    MutationSpecificationError,
)


_ROOT = Path(__file__).resolve().parents[1]
_RUN_PATH = _ROOT / "tests/data/fi_apply_sibling_mutation_run_v1.json"


def test_apply_sibling_patch_has_one_exact_anchor() -> None:
    source = (_ROOT / KERNEL).read_text(encoding="utf-8")
    assert source.count(_PATCH_SIBLING_DROP.anchor) == 1
    assert _PATCH_SIBLING_DROP.apply(source) != source

    with pytest.raises(MutationSpecificationError, match="found 0"):
        _PATCH_SIBLING_DROP.apply("no apply anchor")


def test_saved_apply_campaign_records_unique_sibling_kill() -> None:
    saved_text = _RUN_PATH.read_text(encoding="utf-8")
    home_marker = "/" + "home" + "/"
    users_marker = "/" + "Users" + "/"
    assert home_marker not in saved_text
    assert users_marker not in saved_text
    report = json.loads(saved_text)

    assert report["schema_id"] == "lawvm.fi.apply_semantic_mutation_run"
    assert report["schema_version"] == 1
    assert report["authority"] == "observation_only"
    assert report["kernel"] == str(KERNEL)
    assert report["kernel_source_sha256"] == hashlib.sha256(
        (_ROOT / KERNEL).read_bytes()
    ).hexdigest()
    assert report["mutant_count"] == 1
    assert report["designated_status_counts"] == {
        "infrastructure_error": 0,
        "killed": 1,
        "survived": 0,
    }
    assert report["unique_kill_count"] == 1
    assert report["unique_kill_status"] == "measured"
    assert report["manual_frontier_rows"] == [
        "fi_apply_precedence_reversal",
        "fi_apply_receipt_or_coverage_omission",
    ]
    mutant = report["mutants"][0]
    assert mutant["mutant_id"] == "fi_apply_sibling_drop"
    assert mutant["designated_selector"] == _DESIGNATED_SELECTOR
    assert mutant["designated_kill"] is True
    assert mutant["uniquely_killed"] is True
    assert mutant["killed_by"] == [_DESIGNATED_SELECTOR]
