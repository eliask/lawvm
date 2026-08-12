"""Contract checks for the observation-only F1 whole-section mutation account."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from scripts.inventory_test_evidence import collect_test_evidence


_ROOT = Path(__file__).resolve().parents[1]
_MATRIX_PATH = _ROOT / "tests/data/fi_f1_whole_section_mutation_matrix_v1.json"
_SCHEMA_ID = "lawvm.fi.f1_whole_section_mutation_matrix"
_SCHEMA_VERSION = 1
Classification = Literal["killed", "equivalent", "manual_frontier", "invalid"]


@dataclass(frozen=True, slots=True)
class MutationRow:
    mutant_id: str
    meaning: str
    scope: str
    witness_test_id: str | None
    classification: Classification
    kill_signal: str
    production_entrypoint: str
    independence: str
    blocking_reason: str


def _text(fields: dict[str, object], key: str, *, row: str) -> str:
    value = fields.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AssertionError(f"{row}: {key} must be a non-empty string")
    return value


def _load_matrix() -> tuple[dict[str, object], tuple[MutationRow, ...]]:
    raw = json.loads(_MATRIX_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    fields = cast(dict[str, object], raw)
    assert fields.get("schema_id") == _SCHEMA_ID
    assert fields.get("schema_version") == _SCHEMA_VERSION
    assert fields.get("kernel_family") == "fi_whole_section_replace_apply"
    assert fields.get("current_apply_owner") == (
        "src/lawvm/finland/apply_structure_ops.py::_apply_whole_section_op"
    )
    assert fields.get("typed_intent_owner") == "src/lawvm/core/canonical_intent.py::Replace"
    assert fields.get("authority") == "observation_only"
    assert fields.get("unique_kill_status") == "not_measured"
    raw_rows = fields.get("rows")
    assert isinstance(raw_rows, list)
    rows: list[MutationRow] = []
    for index, raw_row in enumerate(raw_rows):
        row_name = f"rows[{index}]"
        assert isinstance(raw_row, dict), row_name
        row = cast(dict[str, object], raw_row)
        classification = _text(row, "classification", row=row_name)
        assert classification in {"killed", "equivalent", "manual_frontier", "invalid"}
        witness = row.get("witness_test_id")
        assert witness is None or isinstance(witness, str)
        blocking_reason = row.get("blocking_reason")
        assert isinstance(blocking_reason, str), f"{row_name}: blocking_reason must be a string"
        rows.append(
            MutationRow(
                mutant_id=_text(row, "mutant_id", row=row_name),
                meaning=_text(row, "meaning", row=row_name),
                scope=_text(row, "scope", row=row_name),
                witness_test_id=witness,
                classification=cast(Classification, classification),
                kill_signal=_text(row, "kill_signal", row=row_name),
                production_entrypoint=_text(row, "production_entrypoint", row=row_name),
                independence=_text(row, "independence", row=row_name),
                blocking_reason=blocking_reason,
            )
        )
    return fields, tuple(rows)


def test_f1_matrix_is_versioned_bounded_and_conservative() -> None:
    fields, rows = _load_matrix()

    assert fields["authority"] == "observation_only"
    assert len(rows) == 8
    assert len({row.mutant_id for row in rows}) == len(rows)
    assert sum(row.classification == "killed" for row in rows) == 4
    assert sum(row.classification == "manual_frontier" for row in rows) == 4
    assert all("replay_authorized" not in row.meaning for row in rows)
    assert all("exact_whole_section_replace" in row.scope for row in rows[:3])
    assert rows[3].scope == "neighboring_f6_migration_frontier"

    for row in rows:
        if row.classification == "killed":
            assert row.witness_test_id is not None
            assert row.production_entrypoint != "not_measured"
            assert "not measured" not in row.kill_signal
            assert row.blocking_reason == ""
        else:
            assert row.witness_test_id is None
            assert row.production_entrypoint == "not_measured"
            assert row.blocking_reason


def test_f1_killed_rows_name_real_fi_production_tests() -> None:
    _, rows = _load_matrix()
    records, failures, _ = collect_test_evidence(_ROOT, scope="fi")
    assert not failures
    declaration_ids = {record.test_id for record in records}

    witness_ids = [row.witness_test_id for row in rows if row.witness_test_id is not None]
    assert len(witness_ids) == 4
    assert len(set(witness_ids)) == len(witness_ids)
    assert all(witness_id in declaration_ids for witness_id in witness_ids)
    assert all(witness_id.startswith("tests/test_fi_") for witness_id in witness_ids)


def test_f1_matrix_load_is_deterministic() -> None:
    first_fields, first_rows = _load_matrix()
    second_fields, second_rows = _load_matrix()
    assert first_fields == second_fields
    assert first_rows == second_rows
