"""Tests for the observation-only test epistemic census."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from scripts.inventory_test_evidence import (
    ManifestError,
    build_report,
    collect_test_evidence,
)


def _write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def _manifest(path: Path, entries: list[dict[str, object]]) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_id": "lawvm.test_epistemic_manifest",
                "schema_version": 1,
                "entries": entries,
            }
        ),
        encoding="utf-8",
    )


def _entry(test_id: str) -> dict[str, object]:
    return {
        "test_id": test_id,
        "phase": "apply",
        "categories": ["independent_semantic"],
        "basis": "synthetic contract witness",
        "source_or_reviewer": "reviewer/test-evidence",
        "proposition": "the typed apply contract is preserved",
        "independence": "not derived from a second implementation",
        "reviewed_on": "2026-08-11",
    }


def test_collect_joins_reviewed_rows_and_keeps_residuals(tmp_path: Path) -> None:
    _write(
        tmp_path / "tests/test_example.py",
        """\
def test_reviewed():
    assert True

def test_unreviewed():
    assert True

class TestContainer:
    def test_method(self):
        assert True
""",
    )
    manifest = tmp_path / "manifest.json"
    _manifest(manifest, [_entry("tests/test_example.py::test_reviewed")])

    records, failures, receipt = collect_test_evidence(
        tmp_path,
        scope="all",
        manifest_path=manifest,
    )

    assert not failures
    assert receipt.status == "measured"
    assert [record.test_id for record in records] == [
        "tests/test_example.py::test_reviewed",
        "tests/test_example.py::test_unreviewed",
        "tests/test_example.py::TestContainer::test_method",
    ]
    assert records[0].status == "annotated"
    assert records[0].categories == ("independent_semantic",)
    assert records[1].status == "unclassified"
    assert records[1].categories == ("unclassified",)
    assert records[2].status == "unclassified"


def test_manifest_unknown_test_is_fail_loud(tmp_path: Path) -> None:
    _write(tmp_path / "tests/test_example.py", "def test_present():\n    assert True\n")
    manifest = tmp_path / "manifest.json"
    _manifest(manifest, [_entry("tests/test_example.py::test_missing")])

    with pytest.raises(ManifestError, match="outside the selected tree"):
        collect_test_evidence(tmp_path, scope="all", manifest_path=manifest)


def test_narrow_scope_ignores_valid_annotations_for_excluded_test_files(tmp_path: Path) -> None:
    _write(tmp_path / "tests/test_fi_example.py", "def test_fi_reviewed():\n    assert True\n")
    _write(tmp_path / "tests/test_example.py", "def test_shared_reviewed():\n    assert True\n")
    manifest = tmp_path / "manifest.json"
    _manifest(
        manifest,
        [
            _entry("tests/test_fi_example.py::test_fi_reviewed"),
            _entry("tests/test_example.py::test_shared_reviewed"),
        ],
    )

    records, failures, receipt = collect_test_evidence(
        tmp_path, scope="fi", manifest_path=manifest
    )

    assert not failures
    assert receipt.status == "measured"
    assert [record.test_id for record in records] == [
        "tests/test_fi_example.py::test_fi_reviewed"
    ]
    assert records[0].status == "annotated"


def test_parse_failure_is_a_typed_residual(tmp_path: Path) -> None:
    _write(tmp_path / "tests/test_broken.py", "def test_broken(:\n    pass\n")

    records, failures, receipt = collect_test_evidence(tmp_path, scope="all")

    assert records == ()
    assert receipt.status == "not_measured"
    assert len(failures) == 1
    assert failures[0].path == "tests/test_broken.py"
    assert failures[0].error_type == "SyntaxError"


def test_real_fi_manifest_is_observation_only_and_phase_scoped() -> None:
    report = build_report(scope="fi")

    assert report["authority"] == "observation_only"
    assert report["schema"] == "lawvm.test_epistemic_inventory.v1"
    manifest = cast(dict[str, object], report["manifest"])
    assert manifest["status"] == "measured"
    summary = cast(dict[str, object], report["summary"])
    annotated_count = cast(int, summary["annotated_count"])
    assert annotated_count >= 34
    assert cast(int, summary["unclassified_count"]) > 0
    rows = cast(list[dict[str, object]], report["tests"])
    annotated = [row for row in rows if row["status"] == "annotated"]
    assert annotated_count == len(annotated)
    assert {row["phase"] for row in annotated} == {
        "target_resolution",
        "normalization",
        "elaboration",
        "lowering",
        "apply",
        "timeline",
        "commencement",
        "citation_routing",
        "source_pathology_authorization",
    }
    assert all("replay_authorized" not in row for row in rows)
