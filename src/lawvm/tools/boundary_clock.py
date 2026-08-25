"""Boundary UTC observation (tooling profile — not semantic core).

Semantic hash-affecting APIs consume ``ObservedUtcInstant`` or a required
``Clock`` constructed here. This module is the sole intentional wall-clock
owner for those paths; ``lawvm.core.utc_clock`` must not call ``datetime.now``.
"""

from datetime import UTC, datetime

from lawvm.core.utc_clock import Clock, ObservedUtcInstant


def observe_utc_now() -> ObservedUtcInstant:
    """Observe the current UTC wall instant at a process/tooling boundary."""
    return ObservedUtcInstant(value=datetime.now(tz=UTC))


def boundary_live_utc_clock() -> Clock:
    """Live UTC clock for boundary-constructed session stores.

    Each call re-reads the wall clock. Prefer ``observe_utc_now().as_clock()``
    when a single frozen observation must stamp a request or hash body.
    """

    def _now() -> datetime:
        return datetime.now(tz=UTC)

    return _now


__all__ = ["boundary_live_utc_clock", "observe_utc_now"]
