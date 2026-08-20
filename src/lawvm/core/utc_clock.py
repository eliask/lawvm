"""Injectable UTC clock for hash-affecting semantic and attestation paths."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol


class UtcClock(Protocol):
    """Callable returning timezone-aware UTC datetimes."""

    def __call__(self) -> datetime: ...


Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Default edge clock: current UTC time.

    injected-clock boundary owner: semantic callers needing deterministic hashes must
    inject an explicit ``clock=``; this is the sole intentional wall-clock
    read retained in semantic core.
    """
    return datetime.now(tz=UTC)


def resolve_clock(clock: Clock | None) -> Clock:
    return clock if clock is not None else utc_now


def utc_now_iso(*, clock: Clock | None = None, timespec: str = "microseconds") -> str:
    """ISO-8601 UTC timestamp for hash-affecting committed fields."""
    return resolve_clock(clock)().isoformat(timespec=timespec)


__all__ = ["Clock", "UtcClock", "resolve_clock", "utc_now", "utc_now_iso"]
