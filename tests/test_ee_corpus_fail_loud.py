"""Production-path witnesses for Estonia corpus acquisition failures."""

import json
import sqlite3
from argparse import Namespace
from types import SimpleNamespace
from typing import Any, cast

import farchive

from lawvm.tools import ee_corpus


def test_phase2_fetch_retains_worker_failure(monkeypatch, tmp_path, capsys) -> None:
    opened: list[FakeArchive] = []

    class FakeArchive:
        def __init__(self, _path, *, readonly: bool) -> None:
            self._conn = sqlite3.connect(":memory:")
            self.readonly = readonly
            self.closed = False
            opened.append(self)

        def get(self, _url):
            return None

        def store(self, _url, _data):
            return None

        def stats(self):
            return SimpleNamespace(
                locator_count=0,
                blob_count=0,
                total_raw_bytes=0,
                total_stored_bytes=0,
            )

        def close(self):
            self._conn.close()
            self.closed = True

    monkeypatch.setattr(cast(Any, farchive), "Farchive", FakeArchive)
    monkeypatch.setattr(
        ee_corpus,
        "_farchive_get_or_fetch",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("HTTP unavailable")),
    )

    result = ee_corpus.phase2_fetch(tmp_path / "ee.farchive", ["123"], workers=1, delay=0.0)

    assert result.cached == 0
    assert result.fetched == 0
    assert result.failed == 1
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.rule_id == "lawvm_ee_corpus_fetch_failed"
    assert failure.stage == "fetch_worker"
    assert "HTTP unavailable" in failure.detail
    assert [archive.readonly for archive in opened] == [False, False, True]
    assert all(archive.closed for archive in opened)
    assert "Fetch failures retained: 1" in capsys.readouterr().err


def test_run_stats_persists_archive_stats_failure(monkeypatch, tmp_path, capsys) -> None:
    db_path = tmp_path / "ee.farchive"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE locator (locator TEXT)")
    conn.execute(
        "CREATE TABLE blob (digest TEXT PRIMARY KEY, raw_size INTEGER NOT NULL, stored_self_size INTEGER NOT NULL)"
    )
    conn.commit()
    conn.close()

    class FakeArchive:
        def __init__(self, path, *, readonly: bool) -> None:
            assert readonly
            self._conn = sqlite3.connect(path)

        def stats(self):
            raise sqlite3.OperationalError("stats unavailable")

        def get(self, _url):
            return None

        def close(self):
            self._conn.close()

    monkeypatch.setattr(cast(Any, farchive), "Farchive", FakeArchive)

    ee_corpus.run_stats(Namespace(db=str(db_path), json=True))

    payload = json.loads(capsys.readouterr().out)
    assert payload["failures"][0]["rule_id"] == "lawvm_ee_corpus_archive_stats_failed"
    assert payload["failures"][0]["stage"] == "archive_stats"


def test_ee_corpus_failure_witness_is_bounded() -> None:
    failure = ee_corpus.EECorpusFailure("i" * 500, "s" * 200, "d" * 500)

    assert len(failure.item_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_ee_corpus_failure"
