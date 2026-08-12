"""Fail-loud ownership tests for substrate exporter optional projections."""

from __future__ import annotations

import subprocess

import pytest

from lawvm.substrate import exporter


class _FailingStore:
    def read_oracle(self, _engine_id: str) -> bytes:
        raise OSError("oracle store unavailable")


def test_relation_edge_oracle_failure_is_typed(monkeypatch) -> None:
    from lawvm.finland import corpus

    monkeypatch.setattr(corpus, "get_corpus_store", lambda: _FailingStore())

    with pytest.raises(exporter.ExporterOracleReadError) as caught:
        exporter._build_fi_relation_edges(
            engine_id="2099/1", corpus_version="fi:corpus:test"
        )

    assert caught.value.engine_id == "2099/1"
    assert "oracle store unavailable" in caught.value.detail


def test_transposition_edge_oracle_failure_is_typed(monkeypatch) -> None:
    from lawvm.finland import corpus

    monkeypatch.setattr(corpus, "get_corpus_store", lambda: _FailingStore())

    with pytest.raises(exporter.ExporterOracleReadError) as caught:
        exporter._build_fi_transposition_edges(
            engine_id="2099/1",
            corpus_version="fi:corpus:test",
            commencement_date="2099-01-01",
        )

    assert caught.value.engine_id == "2099/1"
    assert "oracle store unavailable" in caught.value.detail


def test_git_provenance_os_failure_keeps_unknown_sentinel(monkeypatch) -> None:
    def _fail(*_args, **_kwargs):
        raise OSError("git unavailable")

    monkeypatch.setattr(subprocess, "run", _fail)

    assert exporter._git_commit() == "unknown"
