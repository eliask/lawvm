"""Validate the generated LawVM Python machine rule index.

The index is derived from ``### PY-…`` headings in
``notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md``. It is evidence of
rule inventory completeness only — not replay, publication, or conformance
authority.
"""

import json
import re
from pathlib import Path
from typing import Any, cast

from scripts.generate_lawvm_python_rule_index import (
    DEFAULT_OUTPUT,
    DEFAULT_SOURCE,
    SCHEMA_ID,
    SCHEMA_VERSION,
    build_rule_index,
    render_rule_index_json,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_INDEX_PATH = _REPO_ROOT / DEFAULT_OUTPUT
_STANDARD_PATH = _REPO_ROOT / DEFAULT_SOURCE

_HEADING_RE = re.compile(r"^###\s+(PY-\d+(?:-\d+)?)\s+—\s+(.+?)\s*$", re.MULTILINE)

_REQUIRED_TOP = (
    "schema_id",
    "schema_version",
    "standard_edition",
    "source",
    "rules",
)
_REQUIRED_RULE = (
    "id",
    "title",
    "profiles",
    "strength",
    "deviation",
    "summary",
)
_STRENGTHS = frozenset({"MUST", "SHOULD", "MAY"})
_DEVIATIONS = frozenset({"not_permitted", "exact_exception_register"})
_PROFILES = frozenset(
    {"universal", "semantic", "boundary", "tooling", "experimental"}
)


def _standard_py_ids() -> list[str]:
    text = _STANDARD_PATH.read_text(encoding="utf-8")
    return [match.group(1) for match in _HEADING_RE.finditer(text)]


def _load_index() -> dict[str, object]:
    payload = json.loads(_INDEX_PATH.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_rule_index_exists_and_parses() -> None:
    assert _INDEX_PATH.is_file(), (
        f"missing {_INDEX_PATH}; run "
        "uv run python scripts/generate_lawvm_python_rule_index.py"
    )
    payload = _load_index()
    missing = [key for key in _REQUIRED_TOP if key not in payload]
    assert missing == [], f"index missing top-level keys: {missing}"
    assert payload["schema_id"] == SCHEMA_ID
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["source"] == DEFAULT_SOURCE
    assert isinstance(payload["standard_edition"], str)
    assert payload["standard_edition"]
    assert not str(payload["standard_edition"]).startswith("1."), (
        "edition must remain 0.9 until owner ratification; do not flip to 1.0 here"
    )

    rules_raw = payload["rules"]
    assert isinstance(rules_raw, list) and rules_raw, "rules must be a non-empty list"
    for raw_any in rules_raw:
        assert isinstance(raw_any, dict)
        raw = cast(dict[str, Any], raw_any)
        missing_rule = [key for key in _REQUIRED_RULE if key not in raw]
        assert missing_rule == [], f"rule missing fields {missing_rule}: {raw!r}"
        rule_id = raw["id"]
        assert isinstance(rule_id, str) and re.fullmatch(r"PY-\d+(?:-\d+)?", rule_id)
        title = raw["title"]
        assert isinstance(title, str) and title.strip()
        profiles = raw["profiles"]
        assert isinstance(profiles, list) and profiles
        assert all(isinstance(p, str) and p in _PROFILES for p in profiles)
        assert raw["strength"] in _STRENGTHS
        assert raw["deviation"] in _DEVIATIONS
        summary = raw["summary"]
        assert isinstance(summary, str) and summary.strip()
        assert len(summary) <= 240


def test_rule_index_covers_every_standard_py_heading() -> None:
    standard_ids = _standard_py_ids()
    assert standard_ids, f"no ### PY- headings in {_STANDARD_PATH}"
    payload = _load_index()
    rules_raw = payload["rules"]
    assert isinstance(rules_raw, list)
    index_ids = [str(cast(dict[str, Any], row)["id"]) for row in rules_raw if isinstance(row, dict)]
    assert index_ids == standard_ids, (
        "rule index order/ids must match standard ### PY- headings:\n"
        f"  missing={sorted(set(standard_ids) - set(index_ids))}\n"
        f"  extra={sorted(set(index_ids) - set(standard_ids))}"
    )


def test_rule_index_ids_are_unique() -> None:
    payload = _load_index()
    rules_raw = payload["rules"]
    assert isinstance(rules_raw, list)
    ids = [str(cast(dict[str, Any], row)["id"]) for row in rules_raw if isinstance(row, dict)]
    assert len(ids) == len(set(ids)), "duplicate rule ids in index"


def test_rule_index_matches_generator_output() -> None:
    text = _STANDARD_PATH.read_text(encoding="utf-8")
    expected = render_rule_index_json(build_rule_index(text))
    actual = _INDEX_PATH.read_text(encoding="utf-8")
    assert actual == expected, (
        f"{_INDEX_PATH} is stale; regenerate with "
        "uv run python scripts/generate_lawvm_python_rule_index.py"
    )


def test_py001_quotes_require_exact_registered_deviations() -> None:
    rules = _load_index()["rules"]
    assert isinstance(rules, list)
    py001, = [row for row in rules if row["id"] == "PY-001"]
    assert py001["deviation"] == "exact_exception_register"
