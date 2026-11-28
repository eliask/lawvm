"""Fail-loud ownership tests for substrate exporter optional projections."""

import random
import sqlite3
import subprocess
from pathlib import Path

import pytest
from farchive import Farchive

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


class _CorruptArchiveStore:
    """A store reading through a real Farchive whose file was corrupted after open."""

    def __init__(self, path: Path) -> None:
        with Farchive(path) as archive:
            archive.store("x://oracle", random.Random(0).randbytes(200_000), storage_class="xml")
        self._archive = Farchive(path, readonly=True)
        size = path.stat().st_size
        with path.open("r+b") as fh:
            fh.seek(size // 2)
            fh.write(b"\xff" * (size - size // 2))

    def read_oracle(self, _engine_id: str) -> bytes | None:
        return self._archive.get("x://oracle")


@pytest.mark.parametrize(
    "build",
    [
        lambda: exporter._build_fi_relation_edges(
            engine_id="2099/1", corpus_version="fi:corpus:test"
        ),
        lambda: exporter._build_fi_transposition_edges(
            engine_id="2099/1",
            corpus_version="fi:corpus:test",
            commencement_date="2099-01-01",
        ),
    ],
)
def test_corrupt_farchive_oracle_read_is_typed(monkeypatch, tmp_path, build) -> None:
    """farchive surfaces a corrupt archive as ``sqlite3.DatabaseError``, not ``OSError``."""
    from lawvm.finland import corpus

    store = _CorruptArchiveStore(tmp_path / "corpus.farchive")
    monkeypatch.setattr(corpus, "get_corpus_store", lambda: store)

    with pytest.raises(exporter.ExporterOracleReadError) as caught:
        build()

    assert caught.value.engine_id == "2099/1"
    assert caught.value.detail.startswith("DatabaseError: ")
    assert isinstance(caught.value.__cause__, sqlite3.DatabaseError)
    assert not isinstance(caught.value.__cause__, OSError)


class _DefectStore:
    def read_oracle(self, _engine_id: str) -> bytes:
        raise TypeError("store defect")


@pytest.mark.parametrize(
    "build",
    [
        lambda: exporter._build_fi_relation_edges(
            engine_id="2099/1", corpus_version="fi:corpus:test"
        ),
        lambda: exporter._build_fi_transposition_edges(
            engine_id="2099/1",
            corpus_version="fi:corpus:test",
            commencement_date="2099-01-01",
        ),
    ],
)
def test_oracle_read_defect_propagates_unwrapped(monkeypatch, build) -> None:
    from lawvm.finland import corpus

    monkeypatch.setattr(corpus, "get_corpus_store", lambda: _DefectStore())

    with pytest.raises(TypeError, match="store defect"):
        build()


def test_git_provenance_os_failure_keeps_unknown_sentinel(monkeypatch) -> None:
    def _fail(*_args, **_kwargs):
        raise OSError("git unavailable")

    monkeypatch.setattr(subprocess, "run", _fail)

    assert exporter._git_commit() == "unknown"
