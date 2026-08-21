"""Dry-run: claim record + closed-outcome toy without LawVM semantic imports."""

import json
from pathlib import Path

import pytest

from tests.test_frozen_slots_discipline import scan_future_annotations_imports

_EXAMPLE_ROOT = Path(__file__).resolve().parents[1] / "examples" / "lawvm_python_standard_adoption"
_REPO_ROOT = Path(__file__).resolve().parents[1]


def test_closed_outcome_terminals() -> None:
    import sys

    sys.path.insert(0, str(_EXAMPLE_ROOT))
    import importlib

    toy_package = importlib.import_module("toy_package")
    Absent = toy_package.Absent
    Rejected = toy_package.Rejected
    Selected = toy_package.Selected
    describe = toy_package.describe
    select_unique = toy_package.select_unique

    assert select_unique(("a", "b"), key="a") == Selected(value="a")
    assert select_unique(("a", "b"), key="z") == Absent(reason="no_match")
    assert select_unique(("a", "a"), key="a") == Rejected(reason="ambiguous")
    assert describe(Selected(value="x")).startswith("selected:")


def test_adoption_toy_does_not_use_pep563_future_annotations() -> None:
    """Guard-liveness: greenfield toy stays on the PY-001 PEP 649 floor."""

    toy_init = _EXAMPLE_ROOT / "toy_package" / "__init__.py"
    text = toy_init.read_text(encoding="utf-8")
    hits = scan_future_annotations_imports(
        text, rel_path=str(toy_init.relative_to(_REPO_ROOT))
    )
    assert hits == []


def test_conformance_claim_targets_0_9() -> None:
    text = (_EXAMPLE_ROOT / "conformance.toml").read_text(encoding="utf-8")
    assert 'edition = "0.9"' in text
    assert 'claim = "targets"' in text


def test_required_public_notes_exist_without_process_docs() -> None:
    standard = _REPO_ROOT / "notes" / "LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md"
    conformance = _REPO_ROOT / "notes" / "LAWVM_PYTHON_CONFORMANCE.md"
    assert standard.is_file()
    assert conformance.is_file()
    preamble = standard.read_text(encoding="utf-8").split("## 1.", 1)[0]
    assert "do not amend PY-*" in preamble


def test_rule_index_lists_core_rules_when_present() -> None:
    index_path = _REPO_ROOT / "tests" / "data" / "lawvm_python_rule_index.json"
    if not index_path.is_file():
        pytest.skip("rule index not generated yet")
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    ids = {row["id"] for row in payload["rules"]}
    assert "PY-200" in ids
    assert "PY-006" in ids
    assert "PY-001" in ids
