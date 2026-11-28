"""Managed worker pool with normal drain and explicit interruption cleanup.

Normal context exit drains pending work. KeyboardInterrupt and handled
SIGTERM/SIGINT request forcible worker shutdown. An exit hook is best effort;
unhandled parent death, SIGKILL and interpreter crashes cannot run cleanup.

Also provides :func:`open_farchive_immutable` for caller-owned sealed snapshots.
Ordinary corpus readers must use WAL-aware read-only archive handles.
"""
import atexit
import signal
import types
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from logging import getLogger
from pathlib import Path
from typing import Any, cast
from collections.abc import Callable, Generator

from lawvm.core.named_swallow import named_swallow

_logger = getLogger(__name__)

def open_farchive_immutable(db_path: Path) -> Any:
    """Open a Farchive as an ``immutable`` read-only SQLite snapshot.

    Unlike ``Farchive(path, readonly=True)`` — which uses ``mode=ro`` and
    therefore still consults the ``-wal``/``-shm`` sidecar files — this opens
    the database with the ``immutable=1`` URI parameter.  That tells SQLite
    the file (and any WAL) cannot change under it, so it maps the main database
    file directly and never touches ``-wal``/``-shm``.

    This matters for concurrent parallel readers on local Linux environment: when many worker
    processes open the same multi-gigabyte archive simultaneously, ``mode=ro``
    opens race on the shared ``-shm`` mapping and surface
    ``sqlite3.OperationalError: disk I/O error`` (and read-WRITE opens surface
    ``unable to open database file`` from WAL/writer-lock setup).
    ``immutable=1`` sidesteps both by never engaging the WAL machinery.

    Correctness contract: the caller must supply a complete checkpointed main
    file and guarantee that file stays unchanged for the handle's lifetime.
    No active writer alone does not establish that premise: committed data
    can remain in WAL after a writer closes. This helper ignores WAL and does
    not construct, checkpoint, or seal a snapshot. Configured corpus paths
    without that custody must use ordinary WAL-aware read-only handles.

    This function is the jurisdiction-neutral factoring of
    ``lawvm.estonia.fetch.open_rt_archive_immutable`` (substrate owner, not
    tooling).  It is kept in lockstep
    with ``farchive._archive.Farchive.__init__`` read-only branch — if that
    constructor's attribute set changes, this must follow.
    """
    import sqlite3

    from farchive import Farchive
    from farchive._archive import (  # type: ignore[import-not-found]
        SCHEMA_VERSION,
        CompressionPolicy,
        detect_schema_version,
    )

    # immutable=1: SQLite treats the DB (and any WAL) as unchanging and maps
    # the main file directly, never opening ``-wal``/``-shm``.
    # immutable alone still permits SQLite to create a missing main file.
    # Read-only mode makes existence part of this reader's opening contract.
    url = db_path.resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(url, uri=True)
    conn.row_factory = sqlite3.Row

    version = detect_schema_version(conn)
    if version != SCHEMA_VERSION:
        conn.close()
        raise RuntimeError(
            f"Farchive DB version {version} is incompatible with current "
            f"SCHEMA_VERSION={SCHEMA_VERSION}. Please run 'farchive migrate'."
        )

    archive = Farchive.__new__(Farchive)
    archive._db_path = db_path
    archive._policy = CompressionPolicy()
    archive._readonly = True
    archive._conn = conn
    archive._events_enabled = (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event'"
        ).fetchone()
        is not None
    )
    archive._dict_cache = {}
    archive._has_dict_for_class = {}
    archive._lock_held = False
    archive._supports_span_series_key = archive._has_column("locator_span", "series_key")
    return archive


@contextmanager
def managed_executor(
    workers: int,
    initializer: Any | None = None,
    initargs: tuple[Any, ...] = (),
) -> Generator[ProcessPoolExecutor]:
    """Drain normal work; request worker kill on interruption or handled signal.

    Python 3.14's public kill_workers() stops active workers as well as queued
    work. Its return records a stop request, not observed process exit. The
    atexit hook is best effort and does not cover abrupt parent death. A failed
    kill request raises with its cause; worker exit remains unconfirmed.

    Usage::

        with managed_executor(8) as pool:
            futures = [pool.submit(fn, item) for item in items]
            for f in as_completed(futures):
                ...

    KeyboardInterrupt requests worker kill and is re-raised to the caller.
    """
    kwargs: dict[str, Any] = {"max_workers": workers}
    if initializer is not None:
        kwargs["initializer"] = initializer
        kwargs["initargs"] = initargs

    executor = ProcessPoolExecutor(**kwargs)
    stop_requested = False

    def _terminate() -> None:
        nonlocal stop_requested
        if stop_requested:
            return
        stop_requested = True
        try:
            # shutdown(cancel_futures=True) leaves active calls running.
            # Public since Python 3.14 (the project's minimum version).
            executor.kill_workers()
        except OSError as exc:
            # kill_workers() absorbs ProcessLookupError (worker already gone);
            # the remaining failure is the OS refusing the kill signal or the
            # wakeup pipe write. That can occur after the executor discards its
            # process handles, so do not claim exit or retry without custody.
            # Any other exception is a defect and propagates unchanged.
            raise RuntimeError(
                "worker pool forcible shutdown failed; worker exit is unconfirmed"
            ) from exc

    # getsignal() returns Handlers | Callable | None; we preserve the raw value
    # for signal.signal() but use a typed alias when calling it.
    _SigHandler = Callable[[int, types.FrameType | None], Any]
    old_sigterm = signal.getsignal(signal.SIGTERM)
    old_sigint = signal.getsignal(signal.SIGINT)

    def _signal_handler(signum: int, frame: Any) -> None:
        _terminate()
        # Restore original handler and re-raise so callers / shells get the
        # correct exit status.
        if signum == signal.SIGTERM:
            signal.signal(signal.SIGTERM, old_sigterm)
            if callable(old_sigterm):
                cast(_SigHandler, old_sigterm)(signum, frame)
            else:
                raise SystemExit(128 + signum)
        else:  # SIGINT
            signal.signal(signal.SIGINT, old_sigint)
            if callable(old_sigint):
                cast(_SigHandler, old_sigint)(signum, frame)
            else:
                raise KeyboardInterrupt

    try:
        # Cleanup owns the hooks before registration: interruption may arrive
        # immediately after any registration call returns.
        atexit.register(_terminate)
        signal.signal(signal.SIGTERM, _signal_handler)
        signal.signal(signal.SIGINT, _signal_handler)
        yield executor
    except KeyboardInterrupt:
        _terminate()
        raise
    finally:
        # Normal exit: clean shutdown (wait for in-flight work to finish).
        # A signal path already requested forcible worker shutdown in
        # ``_terminate``; waiting here would re-join every in-flight U.S. bench
        # worker and make Ctrl-C/timeout teardown appear hung.  Wrap in
        # ``named_swallow`` so a shutdown failure during finally is witnessed
        # (WARNING) rather than silently swallowed — AND let the finally block
        # continue to unregister atexit/signal handlers so the process does not
        # leak state.
        #
        # log_emitter sanctioned (iter3 W2 §3.2 evidence-path audit):
        # this swallow fires in the ``finally`` of the managed-executor
        # contextmanager teardown (signal/atexit-adjacent). There is no
        # findings_out accumulator in scope here — the teardown runs at
        # context-exit, not within any per-statute compile fold. Per
        # ``core/named_swallow.py`` docstring's IO/utility-boundary sanctioned
        # use, the swallow stays on the inline ``emit=lambda`` (stderr WARNING
        # via ``_logger.warning``); per-statute evidence-ledger reach is
        # structurally not applicable.
        try:
            if not stop_requested:
                with named_swallow(
                    rule_id="tools_worker_pool_cleanup_shutdown",
                    default=None,
                    jurisdiction=None,
                    clause_text=f"max_workers={workers} cleanup=normal-exit",
                    emit=lambda f: _logger.warning(
                        "named_swallow[%s] during finally executor.shutdown: %s",
                        f.detail.get("rule_id", ""),
                        f.detail.get("exception_message", ""),
                    ),
                ):
                    executor.shutdown(wait=True)
        finally:
            try:
                atexit.unregister(_terminate)
            finally:
                try:
                    signal.signal(signal.SIGTERM, old_sigterm)
                finally:
                    signal.signal(signal.SIGINT, old_sigint)
