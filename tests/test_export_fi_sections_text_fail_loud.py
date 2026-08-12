"""Production-path witnesses for FI sections-text projection failures."""
from __future__ import annotations

import json

from lawvm.tools import export_fi_sections_text


class _BrokenStore:
    def read_oracle(self, _statute_id: str) -> bytes:
        raise RuntimeError("oracle read unavailable")


class _EmptyStore:
    def read_oracle(self, _statute_id: str) -> None:
        return None


def test_sections_projection_retains_oracle_read_failure() -> None:
    rows, diagnostics = export_fi_sections_text._project_sections_for_statute(
        "1990/1", _BrokenStore()
    )

    assert rows == []
    assert diagnostics[0]["rule_id"] == "lawvm_fi_sections_text_oracle_read_failed"
    assert diagnostics[0]["stage"] == "read_oracle"
    assert "oracle read unavailable" in diagnostics[0]["detail"]


def test_sections_projection_retains_missing_oracle_witness() -> None:
    rows, diagnostics = export_fi_sections_text._project_sections_for_statute(
        "1990/1", _EmptyStore()
    )

    assert rows == []
    assert diagnostics[0]["rule_id"] == "lawvm_fi_sections_text_oracle_unavailable"


def test_sections_export_store_failure_is_emitted(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(
        export_fi_sections_text,
        "_load_corpus_store",
        lambda: (_ for _ in ()).throw(RuntimeError("store unavailable")),
    )

    assert export_fi_sections_text.export_fi_sections_text([], data_dir=str(tmp_path)) == 0

    payload = json.loads(capsys.readouterr().err)
    assert payload["rule_id"] == "lawvm_fi_sections_text_corpus_store_failed"
    assert payload["stage"] == "load_corpus_store"
    assert "store unavailable" in payload["detail"]


def test_sections_export_failure_witness_is_bounded() -> None:
    failure = export_fi_sections_text.FISectionsTextExportFailure(
        "s" * 500, "t" * 200, "d" * 500
    )

    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_fi_sections_text_export_failure"
