"""Canonical legal-state heads with a bounded copy-on-write cache.

The IR trees are immutable. A replay fold therefore presents the same
``IRStatute`` object as the next operation's ``before`` state that the prior
operation returned as its ``after`` state. Recomputing its complete JSON
projection at every observation is redundant and quadratic in the number of
operations. ``StateHeadCache`` memoizes only the two most recent immutable
state objects, so it cannot retain an entire replay history.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import cast

from lawvm.core.ir import IRNode, IRStatute
from lawvm.substrate.canonical_json import JsonValue, semantic_hash


StateHeadState = IRNode | IRStatute


def canonical_state_head(state: StateHeadState) -> str:
    """Compute the canonical full-state commitment for one immutable state."""

    if type(state) not in {IRNode, IRStatute}:
        raise TypeError("state head requires exactly IRNode or IRStatute")
    return semantic_hash(cast(JsonValue, state.to_jsonable_dict()))


@dataclass(slots=True)
class StateHeadCache:
    """Two-entry identity cache for sequential immutable replay states."""

    _entries: list[tuple[StateHeadState, str]] = field(default_factory=list)

    def head(self, state: StateHeadState) -> str:
        if type(state) not in {IRNode, IRStatute}:
            raise TypeError("state head cache requires exactly IRNode or IRStatute")
        for cached_state, cached_head in reversed(self._entries):
            if cached_state is state:
                return cached_head
        computed = canonical_state_head(state)
        self._entries.append((state, computed))
        if len(self._entries) > 2:
            del self._entries[:-2]
        return computed


__all__ = ["StateHeadCache", "StateHeadState", "canonical_state_head"]
