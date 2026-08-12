"""Production-path ownership tests for the SQL CLI failure boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.tools import sql_query


class _FakeConnection:
    def __init__(self, *, fail_query: bool = False, fail_describe: bool = False) -> None:
        self.fail_query = fail_query
        self.fail_describe = fail_describe

    def execute(self, query: str):
        if self.fail_query and not query.startswith("CREATE VIEW"):
            raise RuntimeError("invalid SQL")
        if self.fail_describe and query.startswith("DESCRIBE"):
            raise RuntimeError("schema unavailable")
        return self

    @property
    def description(self):
        return [("value",)]

    def fetchall(self):
        return [(1,)]

    def fetchone(self):
        return (1,)

    def close(self) -> None:
        return None


class _FakeDuckDB:
    def __init__(self, connection: _FakeConnection) -> None:
        self.connection = connection

    def connect(self, _path: str) -> _FakeConnection:
        return self.connection


def _install_fake_duckdb(monkeypatch, connection: _FakeConnection) -> None:
    monkeypatch.setattr(sql_query, "_check_duckdb", lambda: True)
    fake = _FakeDuckDB(connection)
    monkeypatch.setattr(sql_query.importlib, "import_module", lambda _name: fake)


def test_query_failure_is_reported_as_bounded_diagnostic(monkeypatch, tmp_path, capsys) -> None:
    _install_fake_duckdb(monkeypatch, _FakeConnection(fail_query=True))

    with pytest.raises(SystemExit) as caught:
        sql_query.run_sql(query="SELECT broken", data_dir=str(tmp_path))

    assert caught.value.code == 1
    error = capsys.readouterr().err
    assert "sql_query_operation_failed:query:no_tables" in error
    assert "invalid SQL" in error


def test_table_description_failure_is_retained_in_table_listing(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    (tmp_path / "statutes.jsonl").write_text('{"statute_id":"1/2000"}\n', encoding="utf-8")
    _install_fake_duckdb(monkeypatch, _FakeConnection(fail_describe=True))

    sql_query.run_sql(data_dir=str(tmp_path))

    output = capsys.readouterr().out
    assert "sql_query_operation_failed:describe:statutes" in output
    assert "schema unavailable" in output
