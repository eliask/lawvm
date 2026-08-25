"""Injectable UTC clock and observed-instant carriers for hash-affecting paths.

Wall-clock observation lives only at the non-semantic boundary
(``lawvm.tools.boundary_clock.observe_utc_now``). Semantic callers must receive
an explicit ``ObservedUtcInstant`` or required ``Clock`` — never ``None``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol


class UtcClock(Protocol):
    """Callable returning timezone-aware UTC datetimes."""

    def __call__(self) -> datetime: ...


Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservedUtcInstant:
    """Boundary-observed UTC instant. Not a clock capability."""

    value: datetime

    def __post_init__(self) -> None:
        if self.value.tzinfo is None:
            raise ValueError("ObservedUtcInstant requires a timezone-aware datetime")
        offset = self.value.utcoffset()
        if offset is None or offset != timedelta(0):
            raise ValueError("ObservedUtcInstant requires a UTC datetime")

    def as_clock(self) -> Clock:
        instant = self.value

        def _clock() -> datetime:
            return instant

        return _clock

    def isoformat(self, *, timespec: str = "microseconds") -> str:
        return self.value.isoformat(timespec=timespec)


def require_utc_datetime(value: datetime) -> datetime:
    """Validate a timezone-aware UTC datetime (no wall read)."""
    return ObservedUtcInstant(value=value).value


def utc_now_iso(*, clock: Clock, timespec: str = "microseconds") -> str:
    """ISO-8601 UTC timestamp for hash-affecting committed fields."""
    return clock().isoformat(timespec=timespec)


__all__ = [
    "Clock",
    "ObservedUtcInstant",
    "UtcClock",
    "require_utc_datetime",
    "utc_now_iso",
]
