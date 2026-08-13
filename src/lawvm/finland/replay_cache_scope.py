"""Explicit ownership boundaries for Finland replay caches.

The Finland frontend has three different useful cache lifetimes:

* source-root metadata caches live only for the amendment/source read that
  created the parsed tree;
* live-state indexes and cited-scope maps are valid only for the current
  amendment snapshot;
* topology/hash contexts installed by :func:`replay_xml` span the complete
  parent replay chain, while pure string/parse caches may remain process-wide
  and bounded.

This module owns the first two cleanup groups at the public one-amendment
boundary.  It is deliberately explicit rather than a blanket ``gc.collect``:
each cache owner names the state it releases, and the ``finally`` guarantee
also covers rejected/missing-source and exception paths.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from typing import ParamSpec, TypeVar

from lawvm.core.elaboration_context import clear_replay_lookup_caches
from lawvm.finland.frontend_compile import clear_cited_scope_caches
from lawvm.finland.metadata import clear_replay_source_caches
from lawvm.finland.source_model import clear_source_model_root_caches
from lawvm.finland.scope import clear_scope_caches

_P = ParamSpec("_P")
_R = TypeVar("_R")


def clear_fi_replay_local_caches() -> None:
    """Clear caches whose validity ends with one amendment snapshot.

    This hook is also safe at the outer parent-replay/task boundary and is
    used there as a final catch-all for work performed before the amendment
    loop or after the last amendment has returned.
    """

    clear_replay_lookup_caches()
    clear_cited_scope_caches()
    clear_scope_caches()
    clear_replay_source_caches()
    clear_source_model_root_caches()


@contextmanager
def fi_amendment_cache_scope() -> Iterator[None]:
    """Release FI amendment-local caches on every exit path."""

    try:
        yield
    finally:
        clear_fi_replay_local_caches()


def with_fi_amendment_cache_scope(
    function: Callable[_P, _R],
) -> Callable[_P, _R]:
    """Decorate a one-amendment entrypoint with the cleanup boundary."""

    @wraps(function)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with fi_amendment_cache_scope():
            return function(*args, **kwargs)

    return wrapped
