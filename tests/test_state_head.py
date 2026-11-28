"""Bounded, exact caching for apply-owned immutable state commitments."""

from collections import OrderedDict
from typing import cast

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.operation_calculus import StateHeadMemo, _CanonicalNodeBytesCache
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.state_head import StateHeadCache, canonical_state_head
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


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


def _statute(label: str) -> IRStatute:
    return IRStatute(statute_id="uk/test/1", title="Test", body=_body(label))


def _node_bytes(node: IRNode) -> bytes:
    return canonical_json_bytes(cast(JsonValue, node.to_jsonable_dict()))


def test_state_head_cache_recomputes_for_changed_state() -> None:
    """Changed premise: another state object never receives a retained head."""
    first = _statute("1")
    cache = StateHeadCache()
    first_head = cache.head(first)

    changed = _statute("2")
    assert cache.head(changed) == canonical_state_head(changed) != first_head
    equal_content = _statute("1")
    assert cache.head(equal_content) == canonical_state_head(equal_content)
    assert cache._entries[-1][0] is equal_content

    cache.clear()
    assert cache._entries == []
    assert cache.head(first) == first_head


def test_state_head_memo_cold_warm_parity() -> None:
    state = _statute("1")
    memo = StateHeadMemo()

    cold = memo.head(state)
    warm = memo.head(state)
    assert cold == warm == canonical_state_head(state)
    assert memo.lookup(state) == cold
    assert StateHeadMemo().canonical_head(state) == cold


def test_state_head_memo_recomputes_for_changed_state() -> None:
    """Changed premise: lookup is identity-bound and clear() drops every entry."""
    first = _statute("1")
    memo = StateHeadMemo()
    first_head = memo.head(first)

    changed = _statute("2")
    assert memo.head(changed) == canonical_state_head(changed) != first_head
    assert memo.lookup(_statute("1")) is None

    memo.clear()
    assert memo.lookup(first) is None
    assert memo.head(first) == first_head


def test_canonical_node_bytes_cache_cold_warm_parity() -> None:
    node = _body("1")
    cache = _CanonicalNodeBytesCache()

    cold = cache.bytes_for(node)
    warm = cache.bytes_for(node)
    assert cold == warm == _node_bytes(node)
    assert cache.encoded_bytes > 0


def test_canonical_node_bytes_cache_recomputes_changed_subtree() -> None:
    """Changed premise: a copy-on-write successor and an evicting bound."""
    original = _body("1")
    cache = _CanonicalNodeBytesCache()
    original_bytes = cache.bytes_for(original)

    (section,) = original.children
    successor = IRNode(
        kind=original.kind,
        children=(section, IRNode(kind=IRNodeKind.SECTION, label="2", text="2")),
    )
    assert cache.bytes_for(successor) == _node_bytes(successor) != original_bytes

    tiny = _CanonicalNodeBytesCache(max_bytes=1)
    assert tiny.bytes_for(successor) == _node_bytes(successor)
    assert tiny.entries == OrderedDict()

    cache.clear()
    assert cache.entries == OrderedDict()
    assert cache.encoded_bytes == 0
    assert cache.bytes_for(original) == original_bytes
