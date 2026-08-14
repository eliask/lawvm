"""Bounded, exact caching for apply-owned immutable state commitments."""

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.state_head import StateHeadCache, canonical_state_head


def _body(label: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label=label, text=label),),
    )


def test_state_head_cache_matches_canonical_hash_and_reuses_identity() -> None:
    state = IRStatute(statute_id="uk/test/1", title="Test", body=_body("1"))
    cache = StateHeadCache()

    expected = canonical_state_head(state)
    assert cache.head(state) == expected
    assert cache.head(state) == expected
    assert len(cache._entries) == 1


def test_state_head_cache_keeps_only_active_copy_on_write_heads() -> None:
    first = IRStatute(statute_id="uk/test/1", title="Test", body=_body("1"))
    second = IRStatute(statute_id="uk/test/1", title="Test", body=_body("2"))
    third = IRStatute(statute_id="uk/test/1", title="Test", body=_body("3"))
    cache = StateHeadCache()

    cache.head(first)
    cache.head(second)
    cache.head(third)

    assert len(cache._entries) == 2
    assert all(state is not first for state, _head in cache._entries)
    assert cache.head(second) == canonical_state_head(second)
    assert cache.head(third) == canonical_state_head(third)
