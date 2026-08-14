"""Tests for the read-only Python-language feature inventory (Python audit L1)."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from scripts.inventory_python_language_features import (
    SCHEMA_ID,
    SCHEMA_VERSION,
    run_inventory,
)


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _features(report: dict[str, object]) -> set[str]:
    rows_raw = report["occurrences"]
    assert isinstance(rows_raw, list)
    rows = cast(list[dict[str, object]], [row for row in rows_raw if isinstance(row, dict)])
    features: set[str] = set()
    for row in rows:
        value = row.get("feature")
        if isinstance(value, str):
            features.add(value)
    return features


def test_inventory_locates_python_features_without_assigning_semantic_authority(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/lawvm/example.py",
        '''from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any, Mapping, Protocol
import json

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Carrier(Protocol):
    value: Any

def inspect(value: Mapping[str, Any]):
    assert value
    if isinstance(value, dict):
        return [item for item in value.values() if item]
    try:
        return json.loads("{}")
    except Exception:
        return None

match value:
    case Carrier(item):
        return item
    case _:
        return None
''',
    )

    first = run_inventory(tmp_path, scope="source", with_roles=False)
    second = run_inventory(tmp_path, scope="source", with_roles=False)

    assert first == second
    assert first["schema_id"] == SCHEMA_ID
    assert first["schema_version"] == SCHEMA_VERSION
    assert first["parse_failures"] == []
    assert {
        "future_annotations",
        "dataclass",
        "dataclass_frozen",
        "dataclass_slots",
        "dataclass_kw_only",
        "dataclass_match_args",
        "typing_any_or_object",
        "mapping_any",
        "protocol_or_typed_dict",
        "assert",
        "comprehension_with_filter",
        "json_decoder_without_strict_hooks",
        "wide_exception_handler",
        "match_statement",
    } <= _features(first)


def test_inventory_keeps_roles_separate_and_records_parse_failures(tmp_path: Path) -> None:
    _write(tmp_path, "src/lawvm/ok.py", "value = 1\n")
    _write(tmp_path, "tests/test_ok.py", "assert True\n")
    _write(tmp_path, "scripts/tool.py", "import importlib\nimportlib.import_module('lawvm.ok')\n")
    _write(tmp_path, "src/lawvm/broken.py", "if :\n")

    source = run_inventory(tmp_path, scope="source", with_roles=False)
    all_files = run_inventory(tmp_path, scope="all", with_roles=False)

    assert source["files_scanned"] == 2
    parse_failures = source["parse_failures"]
    assert isinstance(parse_failures, list)
    assert len(parse_failures) == 1
    assert all_files["files_scanned"] == 4
    occurrences = all_files["occurrences"]
    assert isinstance(occurrences, list)
    rows = cast(list[dict[str, object]], [row for row in occurrences if isinstance(row, dict)])
    assert {row["role"] for row in rows if isinstance(row.get("role"), str)} >= {
        "tests",
        "tooling",
    }
    assert all_files["roles"] == {
        "status": "not_requested",
        "reason": "run_inventory(..., with_roles=True) was not requested",
    }


def test_current_source_role_join_is_measured_and_firewall_parse_clean() -> None:
    report = run_inventory(Path(__file__).resolve().parents[1], scope="source", with_roles=True)
    roles = report["roles"]
    assert isinstance(roles, dict)
    roles = cast(dict[str, object], roles)
    status = roles.get("status")
    module_count = roles.get("module_count")
    cone_count = roles.get("cone_count")
    firewall_parse_failures = roles.get("firewall_parse_failures")
    assert status == "measured"
    assert isinstance(module_count, int) and module_count >= 1000
    assert isinstance(cone_count, int) and cone_count >= 500
    assert firewall_parse_failures == []
    assert report["parse_failures"] == []
