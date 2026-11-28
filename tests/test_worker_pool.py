"""Tests for lawvm.substrate.worker_pool — managed_executor and open_farchive_immutable."""
import pickle
import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from pathlib import Path

import pytest

import lawvm.substrate.worker_pool as worker_pool
from lawvm.substrate.worker_pool import managed_executor, open_farchive_immutable

def _identity(x: int) -> int:
    return x


def _slow_worker(x: int) -> int:
    """Worker that sleeps briefly — used to verify workers can be active."""
    time.sleep(0.05)
    return x * 2


def test_managed_executor_basic_results() -> None:
    """Workers produce correct results under normal operation."""
    inputs = list(range(10))
    with managed_executor(2) as pool:
        futures = [pool.submit(_identity, i) for i in inputs]
        results = sorted(f.result() for f in as_completed(futures))
    assert results == inputs


def test_managed_executor_terminates_workers_after_context() -> None:
    """After the context exits normally, no worker processes survive."""
    # We can't directly inspect child PIDs from outside, but we can verify
    # that the pool shuts down without hanging (i.e., workers exit within
    # the context's lifetime).
    with managed_executor(2) as pool:
        futs = [pool.submit(_slow_worker, i) for i in range(4)]
        results = [f.result() for f in as_completed(futs)]

    assert sorted(results) == [0, 2, 4, 6]


def test_managed_executor_reraises_keyboard_interrupt() -> None:
    """KeyboardInterrupt propagates out of the context manager."""
    with pytest.raises(KeyboardInterrupt):
        with managed_executor(2) as pool:
            raise KeyboardInterrupt


def test_managed_executor_signal_cleanup_does_not_wait_again(monkeypatch) -> None:
    """An interrupted pool must not rejoin workers in the context ``finally``."""
    shutdown_calls: list[tuple[bool, bool]] = []

    class _FakeExecutor:
        def __init__(self, **_kwargs) -> None:
            pass

        def shutdown(self, *, wait: bool, cancel_futures: bool = False) -> None:
            shutdown_calls.append((wait, cancel_futures))

        def kill_workers(self) -> None:
            shutdown_calls.append((False, True))

    monkeypatch.setattr(worker_pool, "ProcessPoolExecutor", _FakeExecutor)
    with pytest.raises(KeyboardInterrupt):
        with worker_pool.managed_executor(2):
            raise KeyboardInterrupt

    assert shutdown_calls == [(False, True)]


def test_managed_executor_kill_defect_propagates_unwrapped(monkeypatch) -> None:
    """Only an OS kill failure becomes the unconfirmed-exit error; a defect propagates."""

    class _FakeExecutor:
        def __init__(self, **_kwargs) -> None:
            pass

        def shutdown(self, *, wait: bool, cancel_futures: bool = False) -> None:
            pass

        def kill_workers(self) -> None:
            raise TypeError("kill defect")

    monkeypatch.setattr(worker_pool, "ProcessPoolExecutor", _FakeExecutor)
    with pytest.raises(TypeError, match="kill defect") as caught:
        with worker_pool.managed_executor(2):
            raise KeyboardInterrupt

    assert isinstance(caught.value.__context__, KeyboardInterrupt)


def _gated_stop_worker(directory: str) -> None:
    root = Path(directory)
    (root / "started").touch()
    deadline = time.monotonic() + 10
    while not (root / "release").exists():
        if time.monotonic() > deadline:
            return
        time.sleep(0.01)
    (root / "completed").touch()


def _worker_stop_process_probe(mode: str, directory: str) -> None:
    """Disposable parent observes its real child, independently of futures."""
    root = Path(directory)
    original = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
    child = None
    stop_failure = None
    acquired_future: Future[None] | None = None
    acquired_pool: ProcessPoolExecutor | None = None
    class_patch = pytest.MonkeyPatch()
    drain_patch: pytest.MonkeyPatch | None = None
    if mode == "disabled":
        # Predecessor control: cancelling pending work leaves the active call.
        class_patch.setattr(
            worker_pool.ProcessPoolExecutor,
            "kill_workers",
            lambda self: self.shutdown(wait=False, cancel_futures=True),
        )
    elif mode == "failure":
        def fail_kill(self) -> None:
            raise OSError("injected worker kill failure")

        class_patch.setattr(worker_pool.ProcessPoolExecutor, "kill_workers", fail_kill)
    try:
        try:
            with managed_executor(1) as pool:
                future = pool.submit(_gated_stop_worker, directory)
                acquired_future = future
                acquired_pool = pool
                deadline = time.monotonic() + 6
                while not (root / "started").exists():
                    if time.monotonic() > deadline:
                        raise RuntimeError("child startup timeout")
                    time.sleep(0.01)
                # Observation only: production uses the public executor API.
                child, = pool._processes.values()
                if mode == "normal":
                    (root / "release").touch()
                elif mode in {"drain_SIGINT", "drain_SIGTERM"}:
                    original_shutdown = pool.shutdown
                    shutdown_patch = pytest.MonkeyPatch()
                    drain_patch = shutdown_patch

                    def interrupted_shutdown(*, wait: bool, cancel_futures: bool = False) -> None:
                        shutdown_patch.setattr(pool, "shutdown", original_shutdown)
                        os.kill(os.getpid(), getattr(signal, mode.removeprefix("drain_")))
                        original_shutdown(wait=wait, cancel_futures=cancel_futures)

                    shutdown_patch.setattr(pool, "shutdown", interrupted_shutdown)
                elif mode in {"interrupt", "disabled", "failure"}:
                    raise KeyboardInterrupt
                else:
                    os.kill(os.getpid(), getattr(signal, mode))
        except KeyboardInterrupt:
            pass
        except SystemExit as exc:
            assert mode in {"SIGTERM", "drain_SIGTERM"} and exc.code == 128 + signal.SIGTERM
        except RuntimeError as exc:
            assert mode == "failure"
            assert "worker exit is unconfirmed" in str(exc)
            assert isinstance(exc.__cause__, OSError)
            assert isinstance(exc.__cause__.__context__, KeyboardInterrupt)
            stop_failure = str(exc)
        assert child is not None
        child.join(timeout=0.25 if mode in {"disabled", "failure"} else 5)
        alive = child.is_alive()
        if mode in {"disabled", "failure"}:
            (root / "release").touch()
            assert acquired_future is not None
            assert acquired_pool is not None
            acquired_future.result(timeout=5)
            acquired_pool.shutdown(wait=True)
            child.join(timeout=5)
        print(json.dumps({
            "child_alive_after_stop": alive,
            "child_completed": (root / "completed").exists(),
            "stop_failure": stop_failure,
            "handlers_restored": original == (
                signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM),
            ),
        }))
    finally:
        if drain_patch is not None:
            drain_patch.undo()
        class_patch.undo()
        (root / "release").touch()
        if child is not None and child.is_alive():
            child.kill()
            child.join(timeout=5)


@pytest.mark.parametrize(
    "mode", ("interrupt", "SIGINT", "SIGTERM", "normal", "disabled", "failure", "drain_SIGINT", "drain_SIGTERM"),
)
def test_managed_executor_real_active_child_stop(tmp_path: Path, mode: str) -> None:
    completed = subprocess.run(
        [sys.executable, __file__, "--stop-probe", mode, str(tmp_path)],
        capture_output=True, text=True, timeout=20, check=True,
    )
    observed = json.loads(completed.stdout)
    assert observed["handlers_restored"]
    assert observed["child_alive_after_stop"] is (mode in {"disabled", "failure"})
    assert observed["child_completed"] is (mode in {"normal", "disabled", "failure"})
    assert bool(observed["stop_failure"]) is (mode == "failure")


@pytest.mark.parametrize(
    "mode", ("setup_failure", "drain_failure", "after_register", "after_term", "after_int"),
)
def test_managed_executor_retires_hooks_when_setup_or_drain_fails(monkeypatch, mode: str) -> None:
    old_term, old_int = object(), object()
    handlers = {signal.SIGTERM: old_term, signal.SIGINT: old_int}
    hooks = []

    def install(sig, handler):
        if mode == "setup_failure" and sig == signal.SIGINT and callable(handler):
            raise ValueError("injected registration failure")
        previous = handlers[sig]
        handlers[sig] = handler
        if callable(handler) and (
            (mode == "after_term" and sig == signal.SIGTERM)
            or (mode == "after_int" and sig == signal.SIGINT)
        ):
            raise KeyboardInterrupt("after installation")
        return previous

    def register(handler):
        hooks.append(handler)
        if mode == "after_register":
            raise KeyboardInterrupt("after registration")

    class Pool:
        def shutdown(self, *, wait):
            if mode == "drain_failure":
                raise TypeError("injected drain failure")

        def kill_workers(self):
            pass

    monkeypatch.setattr(worker_pool, "ProcessPoolExecutor", lambda **_: Pool())
    monkeypatch.setattr(worker_pool.atexit, "register", register)
    monkeypatch.setattr(worker_pool.atexit, "unregister", hooks.remove)
    monkeypatch.setattr(worker_pool.signal, "getsignal", lambda sig: handlers[sig])
    monkeypatch.setattr(worker_pool.signal, "signal", install)
    error = ValueError if mode == "setup_failure" else TypeError if mode == "drain_failure" else KeyboardInterrupt
    with pytest.raises(error):
        with managed_executor(1):
            pass
    assert not hooks
    assert handlers == {signal.SIGTERM: old_term, signal.SIGINT: old_int}


def _noop_init(val: int) -> None:
    # Module-level so it is picklable for the forkserver/spawn worker init
    # (Python 3.14's default Linux start method is no longer fork). Just
    # verifies the pool starts with an initializer; no side effects tested.
    pass


def test_managed_executor_with_initializer() -> None:
    """initializer/initargs are forwarded to ProcessPoolExecutor correctly."""
    with managed_executor(2, initializer=_noop_init, initargs=(42,)) as pool:
        result = pool.submit(_identity, 7).result()

    assert result == 7


def test_managed_executor_cleans_up_on_exception() -> None:
    """Pool is shut down even when an exception escapes the body."""
    class _Boom(Exception):
        pass

    with pytest.raises(_Boom):
        with managed_executor(2) as pool:
            _ = pool.submit(_identity, 1)
            raise _Boom("test")

    # If we reach here the finally block ran; no deadlock.


# ---------------------------------------------------------------------------
# open_farchive_immutable tests
# ---------------------------------------------------------------------------


def test_open_farchive_immutable_opens_real_archive(tmp_path: Path) -> None:
    """open_farchive_immutable opens an existing Farchive in read-only mode.

    Creates a minimal real farchive (write-mode), closes it, then opens it
    immutable and verifies the handle is read-only and operational.
    """
    from farchive import Farchive

    db = tmp_path / "test.farchive"
    # Create a valid farchive so the schema version matches.
    arch = Farchive(db)
    arch.store("test://source", b"archived source")
    arch.close()

    immutable = open_farchive_immutable(db)
    try:
        assert immutable._readonly is True
        assert immutable._db_path == db
        assert immutable.get("test://source") == b"archived source"
        # The connection must be live (not closed).
        immutable._conn.execute("SELECT 1")
    finally:
        immutable.close()


def test_open_farchive_immutable_raises_on_invalid_db(tmp_path: Path) -> None:
    """open_farchive_immutable raises RuntimeError for a wrong-version DB."""
    # An existing empty DB has schema version 0 != SCHEMA_VERSION, so it
    # retains the distinct incompatible-schema refusal.
    bad = tmp_path / "bad.farchive"
    # Create an empty (non-farchive) SQLite file so the connect succeeds.
    import sqlite3

    sqlite3.connect(str(bad)).close()
    with pytest.raises(RuntimeError, match="SCHEMA_VERSION"):
        open_farchive_immutable(bad)


@pytest.mark.parametrize("missing_parent", (False, True))
def test_open_farchive_immutable_never_creates_missing_archive(
    tmp_path: Path, missing_parent: bool,
) -> None:
    import sqlite3

    path = tmp_path / "absent" / "source.farchive" if missing_parent else tmp_path / "source.farchive"
    with pytest.raises(sqlite3.OperationalError, match="unable to open database file"):
        open_farchive_immutable(path)
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def _committed_wal_archive(tmp_path: Path):
    """A closed writer leaves a commit in WAL behind an older read transaction."""
    import sqlite3
    from farchive import Farchive

    path = tmp_path / "unsealed.farchive"
    with Farchive(path) as archive:
        archive.store("test://first", b"first")
    anchor = None
    try:
        with Farchive(path) as writer:
            # farchive 3.1.2 writable opens request DELETE journaling, where the
            # anchor reader's SHARED lock blocks this commit. Request WAL
            # explicitly before the anchor opens so the fixture exercises the
            # committed-WAL route it asserts.
            assert writer._conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            writer._conn.execute("PRAGMA wal_autocheckpoint=0")
            anchor = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            anchor.execute("BEGIN")
            assert anchor.execute("SELECT count(*) FROM locator_span").fetchone() == (1,)
            writer.store("test://second", b"committed WAL payload")
            assert writer._conn.in_transaction is False
        assert path.with_name(path.name + "-wal").stat().st_size > 0
        # This reproduces the predecessor's incomplete view; no active writer
        # is needed for immutable mode to omit an already committed source.
        with open_farchive_immutable(path) as unsealed:
            assert unsealed.get("test://second") is None
        before = path.read_bytes()
        yield path
        assert path.read_bytes() == before
    finally:
        if anchor is not None:
            anchor.close()


def _assert_bench_worker_reads_committed_wal(
    _committed_wal_archive: Path, monkeypatch: pytest.MonkeyPatch, route: str,
) -> None:
    """Real worker archive paths; downstream legal scoring is stubbed."""
    from lawvm.tools import _worker_pool

    def forbidden(*args, **kwargs):
        pytest.fail("unsealed worker source reached the retired immutable route")

    monkeypatch.setattr(worker_pool, "open_farchive_immutable", forbidden)
    monkeypatch.setattr(_worker_pool, "open_farchive_immutable", forbidden)
    observed = []
    path = _committed_wal_archive
    if route == "ee":
        from lawvm.tools import ee_bench

        def score(_group, _base, _oracle, _title, archive):
            observed.append(archive.get("test://second"))
            return b"scored"

        monkeypatch.setattr(ee_bench, "_WORKER_DB_PATH", str(path))
        monkeypatch.setattr(ee_bench, "_score_one_pair", score)
        assert ee_bench._score_one_pair_worker(("group", "base", "oracle")) == b"scored"
    elif route == "uk":
        from lawvm.tools import uk_bench

        def score(_entry, archive, **kwargs):
            observed.append(archive.get("test://second"))
            return uk_bench._BenchResult(
                statute_id="test", act_type="ukpga", year=2000,
                n_effects=0, n_enacted_eids=0, n_oracle_eids=0, n_common=0,
                score=1.0, bench_status="OK",
            )

        monkeypatch.setattr(uk_bench, "_WORKER_DB_PATH", str(path))
        monkeypatch.setattr(uk_bench, "_score_statute", score)
        assert uk_bench._score_statute_worker({"statute_id": "test"}).bench_status == "OK"
    else:
        from lawvm.tools import nz_bench

        def score(archive, _work, _path):
            observed.append(archive.get("test://second"))
            return b"scored"

        monkeypatch.setattr(nz_bench, "_WORKER_ARCHIVE", None)
        monkeypatch.setattr(nz_bench, "_WORKER_CACHE_CM", None)
        monkeypatch.setattr(nz_bench, "_WORKER_DB_PATH", None)
        monkeypatch.setattr(nz_bench, "_score_one_work", score)
        try:
            nz_bench._worker_init(str(path))
            assert nz_bench._score_one_work_worker("work") == b"scored"
        finally:
            if nz_bench._WORKER_CACHE_CM is not None:
                nz_bench._WORKER_CACHE_CM.__exit__(None, None, None)
    assert observed == [b"committed WAL payload"]


def _bench_wal_reader_process(route: str, path: str) -> int:
    import os

    with pytest.MonkeyPatch.context() as monkeypatch:
        _assert_bench_worker_reads_committed_wal(Path(path), monkeypatch, route)
    return os.getpid()


@pytest.mark.parametrize("route", ("ee", "uk", "nz"))
def test_bench_worker_reads_committed_wal_without_immutable_predecessor(
    _committed_wal_archive: Path, route: str,
) -> None:
    import os
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=1) as pool:
        child_pid = pool.submit(
            _bench_wal_reader_process, route, str(_committed_wal_archive),
        ).result(timeout=30)
    assert child_pid != os.getpid()


# ---------------------------------------------------------------------------
# Forkserver-safe initializer picklability tests (#210 / #223)
# ---------------------------------------------------------------------------
#
# Under Python 3.14 the default Linux multiprocessing start method is
# ``forkserver`` (not ``fork``).  ProcessPoolExecutor initializer functions
# must be picklable module-level callables — local closures or lambdas fail
# with ``AttributeError`` in forkserver workers.  These tests verify that each
# jurisdiction's parallel bench initializer satisfies that contract.


def test_uk_bench_worker_initializer_is_picklable() -> None:
    """_configure_uk_bench_worker is a module-level function (picklable for forkserver)."""
    from lawvm.tools.uk_bench import _configure_uk_bench_worker

    pickled = pickle.dumps(_configure_uk_bench_worker)
    assert pickle.loads(pickled) is _configure_uk_bench_worker


def test_no_bench_worker_initializer_is_picklable() -> None:
    """_init_no_bench_worker is a module-level function (picklable for forkserver)."""
    from lawvm.tools.no_bench import _init_no_bench_worker

    pickled = pickle.dumps(_init_no_bench_worker)
    assert pickle.loads(pickled) is _init_no_bench_worker


def test_nz_bench_worker_init_is_picklable() -> None:
    """nz_bench._worker_init is a module-level function (picklable for forkserver)."""
    from lawvm.tools.nz_bench import _worker_init as nz_worker_init

    pickled = pickle.dumps(nz_worker_init)
    assert pickle.loads(pickled) is nz_worker_init


def test_ee_bench_worker_initializer_is_picklable() -> None:
    """ee_bench._init_worker is a module-level function (picklable for forkserver)."""
    from lawvm.tools.ee_bench import _init_worker as ee_init_worker

    pickled = pickle.dumps(ee_init_worker)
    assert pickle.loads(pickled) is ee_init_worker


def test_us_bench_worker_init_is_picklable() -> None:
    """us_federal bench._worker_init is a module-level function (picklable for forkserver)."""
    from lawvm.us_federal.bench import _worker_init as us_worker_init

    pickled = pickle.dumps(us_worker_init)
    assert pickle.loads(pickled) is us_worker_init


if __name__ == "__main__" and sys.argv[1:2] == ["--stop-probe"]:
    _worker_stop_process_probe(sys.argv[2], sys.argv[3])
