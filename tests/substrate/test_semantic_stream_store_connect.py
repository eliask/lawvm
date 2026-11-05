"""_connect lock-lease semantics: release exactly when no connection is leased."""

from datetime import datetime, timezone

import pytest

from lawvm.core.semantic_stream_store import SemanticStreamStore


def _clock() -> datetime:
    return datetime(2023, 1, 1, tzinfo=timezone.utc)


def _store(tmp_path):
    return SemanticStreamStore(tmp_path / "s.sqlite3", clock=_clock)


def test_connect_success_holds_lease(tmp_path):
    store = _store(tmp_path)
    conn = store._connect()
    assert conn is store._connection
    assert store._lock.locked()
    store._release_connection()
    assert not store._lock.locked()


def test_connect_new_connection_holds_lease(tmp_path):
    store = _store(tmp_path)
    previous = store._connection
    assert previous is not None
    previous.close()
    store._connection = None
    conn = store._connect()
    assert conn is store._connection
    assert store._lock.locked()
    store._release_connection()
    assert not store._lock.locked()


def test_connect_failure_releases_lock(tmp_path, monkeypatch):
    store = _store(tmp_path)

    def _boom():
        raise OSError("no fs")

    monkeypatch.setattr(store, "_open_new", _boom)
    store._connection = None
    with pytest.raises(OSError):
        store._connect()
    assert not store._lock.locked()


def test_connect_baseexception_releases_lock(tmp_path, monkeypatch):
    store = _store(tmp_path)

    class _Fatal(BaseException):
        pass

    def _boom():
        raise _Fatal()

    monkeypatch.setattr(store, "_open_new", _boom)
    store._connection = None
    with pytest.raises(_Fatal):
        store._connect()
    assert not store._lock.locked()
