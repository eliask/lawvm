"""Replay for Estonia ops and explain, opening a writer only to cache a fetch."""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

from lawvm.estonia.fetch import open_rt_archive
from lawvm.estonia.replay import EEPitResult

if TYPE_CHECKING:
    from farchive import Farchive


class _ReplayCache:
    """Start on the cutoff reader and switch handles on the first replay store."""

    def __init__(self, reader: Farchive, stack: ExitStack) -> None:
        self._archive: Farchive | None = reader
        self._stack = stack
        self._writable = False

    def _active_archive(self) -> Farchive:
        # Replay can account for a failed fetch and continue reading other URLs.
        if self._archive is None:
            self._archive = self._stack.enter_context(open_rt_archive(readonly=True))
        return self._archive

    def get(self, url: str) -> bytes | None:
        return self._active_archive().get(url)

    def has(self, url: str, *, max_age_hours: float) -> bool:
        return self._active_archive().has(url, max_age_hours=max_age_hours)

    def store(self, url: str, data: bytes) -> None:
        if not self._writable:
            # Farchive's writable open may need to switch the journal mode.
            self._archive = None
            self._stack.close()
            self._archive = self._stack.enter_context(open_rt_archive())
            self._writable = True
        self._active_archive().store(url, data)


def replay_ee_diagnostic(
    base_id: str,
    *,
    oracle_id: str,
    as_of: str = "",
    verbose: bool = False,
) -> EEPitResult:
    """Resolve an omitted cutoff from the oracle, then replay on the same archive."""
    import lawvm.estonia.acquisition  # noqa: F401  # Install the RT source adapter for standalone callers.
    from lawvm.estonia.fetch import extract_effective_date, fetch_rt_xml
    from lawvm.estonia.replay import replay_ee_to_pit

    with ExitStack() as stack:
        reader = stack.enter_context(open_rt_archive(readonly=True))
        if not as_of:
            oracle_xml = fetch_rt_xml(oracle_id, archive=reader)
            as_of = extract_effective_date(oracle_xml) or "9999-12-31"
        return replay_ee_to_pit(
            base_id,
            as_of,
            archive=_ReplayCache(reader, stack),
            oracle_id=oracle_id or None,
            verbose=verbose,
        )
