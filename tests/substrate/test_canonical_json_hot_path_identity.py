"""Canonical JSON v1 bytes, diagnostics and hashes against a pinned predecessor.

The fixtures are byte-identical modules from ea679c14d. Exact builtin trees
may encode when only the predecessor's Python validation walk exhausted its
stack. All typed failures and polymorphic evaluation retain their behavior.
"""

import hashlib
import importlib.util
import sys
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lawvm.core.frozen_values import FrozenDict
from lawvm.core import timeline_identity as timeline_identity_module
from lawvm.core.timeline_identity import (
    TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID,
    require_exact_timeline_identity_projection,
    timeline_identity_hash,
    timeline_identity_hex_digest,
)
from lawvm.runtime_frame_reserve import run_with_reserved_frame_stack
from lawvm.substrate import roots
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    canonical_json_bytes,
    is_exact_json_tree,
)

_FIXTURES = Path(__file__).with_name("fixtures") / "canonical_json_predecessor"
# sha256 of `git show ea679c14d:<path>` stdout, checked against the raw fixtures.
_PREDECESSOR_SHA256 = {
    "canonical_json.py": "815bfa24ceda356f977874319ae888065e3476f11b2b424cd1d6c562899b692e",
    "timeline_identity.py": "038b9b56b964f12c96de992b60f5f939e8cb57c216ff52ec62a7d8c0c7372051",
}


def _load_predecessor(name: str, filename: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _FIXTURES / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_oracle_json = _load_predecessor("lawvm.substrate.canonical_json", "canonical_json.py")
# Load timeline defaults against the predecessor encoder, then restore imports.
_current_json = sys.modules["lawvm.substrate.canonical_json"]
try:
    sys.modules["lawvm.substrate.canonical_json"] = _oracle_json
    _oracle_timeline = _load_predecessor("lawvm.core.timeline_identity", "timeline_identity.py")
finally:
    sys.modules["lawvm.substrate.canonical_json"] = _current_json
_oracle_canonical_json_bytes = _oracle_json.canonical_json_bytes
_oracle_timeline_projection = _oracle_timeline.require_exact_timeline_identity_projection
_oracle_timeline_hash = _oracle_timeline.timeline_identity_hash
_oracle_timeline_hex = _oracle_timeline.timeline_identity_hex_digest


@pytest.mark.parametrize("filename", _PREDECESSOR_SHA256)
def test_predecessor_fixture_is_byte_identical(filename: str) -> None:
    assert hashlib.sha256((_FIXTURES / filename).read_bytes()).hexdigest() == _PREDECESSOR_SHA256[filename]



class _StrSub(str):
    pass


class _IntSub(int):
    pass


class _DictSub(dict[Any, Any]):
    pass


class _ListSub(list[Any]):
    pass


# Exceeds sys.get_int_max_str_digits(): encoder ValueError. Kept out of the
# hypothesis strategies because hypothesis cannot repr it; hand cases carry it.
_HUGE = 10**5000


def _faking_meta(base: type) -> type:
    """Metaclass whose classes hash and compare equal to ``base`` itself.

    A type test by set/dict membership (``type(x) in {str}``) would admit such
    a subclass as the exact builtin; an identity test refuses it.
    """

    class FakingMeta(type):
        def __eq__(cls, other: object) -> bool:
            return other is base or type.__eq__(cls, other)

        def __hash__(cls) -> int:
            return hash(base)

    return FakingMeta


class _FakeStr(str, metaclass=_faking_meta(str)):
    pass


class _FakeInt(int, metaclass=_faking_meta(int)):
    pass


class _FakeList(list[Any], metaclass=_faking_meta(list)):
    pass


class _FakeDict(dict[Any, Any], metaclass=_faking_meta(dict)):
    pass

_TEXT_POOL = [
    "",
    "plain ascii",
    "quote\" back\\slash \n\t\x00\x1f",
    "\x80",
    "\xa0nbsp",
    "§ 3 mom.",
    "ä ö å",
    "￿",
    "ÿĀ",
    "퟿",
    "😀 emoji",
    "\U00010000",
    "\U0010ffff",
    "mixed ä😀\u0080 \U00010000",
    "\ud800",
    "\udfff",
    "pre\udc00post",
    "ok\U0001f600\ud83d",  # astral then lone high surrogate
]

_texts = st.one_of(
    st.sampled_from(_TEXT_POOL),
    st.text(max_size=12),
    st.text(
        alphabet=st.sampled_from(["a", "\x80", "ä", "￿", "😀", "\ud800", "\udfff", '"']),
        max_size=8,
    ),
)
_bad_leaf = st.one_of(
    st.floats(allow_nan=True, allow_infinity=True),
    st.just(1.5),
    st.just(b"bytes"),
    st.just({"set"}),
    st.just(frozenset({"x"})),
    st.just(_StrSub("sub")),
    st.just(_IntSub(3)),
    st.just(_FakeStr("fake")),
    st.just(_FakeStr("fake\ud800")),
    st.just(_FakeInt(7)),
    st.just(object()),
    st.just(1 + 2j),
)
_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.sampled_from([0, -1, 2**63, -(2**63)]),
    _texts,
)
_leaf = st.one_of(_scalars, _scalars, _scalars, _bad_leaf)
_keys = st.one_of(
    _texts,
    st.sampled_from(["a", "b", "c", "k"]),
    st.sampled_from([1, None, 2**70, 1.5, b"k", ("t",), True]),
    st.just(_StrSub("sk")),
    st.just(_FakeStr("fk")),
)


def _frozen_or_plain(mapping: dict[str, Any]) -> Any:
    """FrozenDict when its closed constructor admits the contents, else the dict."""

    try:
        return FrozenDict(cast(Any, mapping))
    except TypeError:
        return mapping


def _containers(children: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    return st.one_of(
        st.lists(children, max_size=4),
        st.lists(children, max_size=4).map(tuple),
        st.dictionaries(_keys, children, max_size=4),
        st.dictionaries(_keys, children, max_size=4).map(_DictSub),
        st.lists(children, max_size=3).map(_ListSub),
        st.lists(children, max_size=3).map(_FakeList),
        st.dictionaries(_keys, children, max_size=3).map(_FakeDict),
        st.dictionaries(st.sampled_from(["a", "b", "c", "d"]), children, max_size=4).map(
            _frozen_or_plain
        ),
    )


_values = st.recursive(_leaf, _containers, max_leaves=14)

# Values weighted toward the production shape: exact str-keyed dict / list trees.
_exact_keys = st.one_of(_texts, st.sampled_from(["a", "b", "c", "k"]))
_exact_values = st.recursive(
    st.one_of(_scalars, _scalars, _bad_leaf),
    lambda children: st.one_of(
        st.lists(children, max_size=4),
        st.dictionaries(_exact_keys, children, max_size=4),
    ),
    max_leaves=20,
)

_SETTINGS = settings(
    max_examples=600,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)


def _outcome(call: Any) -> tuple[str, Any]:
    try:
        return ("ok", call())
    except Exception as exc:  # noqa: BLE001 - differential test compares every raise
        # The separately loaded modules have distinct class objects but the same
        # nominal exception types. Preserve the full type name and message,
        # including RecursionError; no exception family is normalized away.
        return ("raise", (type(exc).__module__, type(exc).__qualname__, str(exc)))


def _assert_same(value: Any, production: Any, oracle: Any) -> None:
    got = _outcome(lambda: production(value))
    want = _outcome(lambda: oracle(value))
    assert got == want, f"production {got!r} != predecessor {want!r}"


@_SETTINGS
@given(_values)
def test_canonical_json_bytes_matches_predecessor_mixed(value: Any) -> None:
    _assert_same(value, canonical_json_bytes, _oracle_canonical_json_bytes)


@_SETTINGS
@given(_exact_values)
def test_canonical_json_bytes_matches_predecessor_exact_trees(value: Any) -> None:
    _assert_same(value, canonical_json_bytes, _oracle_canonical_json_bytes)


@_SETTINGS
@given(_values)
def test_timeline_identity_matches_predecessor_mixed(value: Any) -> None:
    _assert_same(value, timeline_identity_hash, _oracle_timeline_hash)
    _assert_same(
        value,
        lambda v: require_exact_timeline_identity_projection(v, path="p") is v,
        lambda v: _oracle_timeline_projection(v, path="p") is v,
    )


@_SETTINGS
@given(_exact_values)
def test_timeline_identity_matches_predecessor_exact_trees(value: Any) -> None:
    _assert_same(value, timeline_identity_hash, _oracle_timeline_hash)


_CASES: list[Any] = [
    {},
    [],
    (),
    None,
    True,
    0,
    -(2**64),
    "",
    "ä",
    "\U00010000",
    {"ä": {"\U0001f600": ["\x80", "￿", " ", "§"]}},
    {"a": "\ud800"},
    {"\ud800": 1},
    {"a": ["ok", {"b": "x\udfffy"}]},
    {"a": 1.0},
    {"a": [1, 2, {"z": float("nan")}]},
    {"x": {"y": {1: "int key"}}},
    {"x": [{"\ud800": 1.5}]},  # surrogate key precedes float: first error wins
    {"x": [1.5, {"\ud800": 1}]},  # float precedes surrogate key
    {"a": {"b": {"c"}}},
    {"a": b"bytes"},
    {"big": _HUGE},
    {_HUGE: 1},
    FrozenDict({"a": FrozenDict({"b": [1, "ä"]})}),
    {"a": FrozenDict({"b": 1.5})},
    {"k": (1, (2, (3, "ä")))},
    {"flag": True, "n": None, "i": 12345678901234567890},
    {"a": _FakeStr("v")},
    {"a": _FakeStr("\ud800")},
    {_FakeStr("k"): 1},
    {"a": _FakeInt(1)},
    {"a": [_FakeList([1, 2.5])]},
    {"a": _FakeDict(b=_FakeInt(1))},
    [_FakeList(["x"]), _FakeDict()],
]


@pytest.mark.parametrize("value", _CASES, ids=[str(i) for i in range(len(_CASES))])
def test_hand_cases_match_predecessor(value: Any) -> None:
    _assert_same(value, canonical_json_bytes, _oracle_canonical_json_bytes)
    _assert_same(value, timeline_identity_hash, _oracle_timeline_hash)


def test_deep_nesting_matches_predecessor() -> None:
    deep: Any = "leaf"
    for _ in range(400):
        deep = {"n": [deep]}
    _assert_same(deep, canonical_json_bytes, _oracle_canonical_json_bytes)
    deep_bad: Any = 1.5
    for _ in range(400):
        deep_bad = {"n": [deep_bad]}
    _assert_same(deep_bad, canonical_json_bytes, _oracle_canonical_json_bytes)
    _assert_same(deep_bad, timeline_identity_hash, _oracle_timeline_hash)


def test_failure_after_walk_prefix_names_first_violation_in_iteration_order() -> None:
    value = {"b": [0, 1.5], "a": ["\ud800"]}  # dict order: b first
    with pytest.raises(CanonicalJsonError, match=r"float is forbidden .* at <root>\.b\[1\]"):
        canonical_json_bytes(value)
    value = {"a": ["\ud800"], "b": [0, 1.5]}
    with pytest.raises(CanonicalJsonError, match=r"forbidden at <root>\.a\[0\]\[0\]"):
        canonical_json_bytes(value)


@_SETTINGS
@given(st.lists(st.text(alphabet=st.characters(exclude_categories=["Cs"]), max_size=8), max_size=6))
def test_roots_match_predecessor_construction(leaves: list[str]) -> None:
    unique = sorted(set(leaves))
    prefix = b"lawvm:d:list\x00"
    expected = "sha256:" + hashlib.sha256(prefix + _oracle_canonical_json_bytes(unique)).hexdigest()
    assert roots.seq_root("d", unique) == expected
    prefix = b"lawvm:d:set\x00"
    expected = "sha256:" + hashlib.sha256(prefix + _oracle_canonical_json_bytes(unique)).hexdigest()
    assert roots.set_root("d", unique) == expected
    mapping = {leaf: leaf for leaf in unique}
    pairs = sorted([[k, v] for k, v in mapping.items()], key=lambda pair: pair[0])
    prefix = b"lawvm:d:map\x00"
    expected = "sha256:" + hashlib.sha256(prefix + _oracle_canonical_json_bytes(pairs)).hexdigest()
    assert roots.map_root("d", mapping) == expected
    prefix = b"lawvm:d\x00"
    expected = "sha256:" + hashlib.sha256(prefix + _oracle_canonical_json_bytes(mapping)).hexdigest()
    assert roots.leaf_hash("d", mapping) == expected


@pytest.mark.parametrize(
    ("value", "exact"),
    [
        ({}, True),
        ([], True),
        ({"a": [1, "x", None, True, {"b": []}]}, True),
        ({"a": "\ud800"}, True),  # strings are not inspected by the shape predicate
        ("scalar", False),
        (None, False),
        ((), False),
        ({"a": (1,)}, False),
        ({"a": 1.5}, False),
        ({1: "k"}, False),
        ({_StrSub("k"): 1}, False),
        ({"a": _StrSub("v")}, False),
        ({"a": _IntSub(1)}, False),
        ({"a": _FakeStr("v")}, False),
        ({"a": _FakeInt(1)}, False),
        ({_FakeStr("k"): 1}, False),
        (_FakeList([1]), False),
        (_FakeDict(a=1), False),
        ({"a": [_FakeList([1])]}, False),
        ({"a": [_FakeDict(a=1)]}, False),
        (_DictSub(a=1), False),
        (_ListSub([1]), False),
        ({"a": [{"b": {1, 2}}]}, False),
        ({"a": [FrozenDict({"b": 1})]}, False),
    ],
)
def test_is_exact_json_tree_admits_only_exact_builtin_trees(value: Any, exact: bool) -> None:
    from lawvm.substrate.canonical_json import is_exact_json_tree

    assert is_exact_json_tree(value) is exact


def _scalar_value_chunks(size: int = 8192) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    for code_point in range(0x110000):
        if 0xD800 <= code_point <= 0xDFFF:
            continue
        current.append(chr(code_point))
        if len(current) == size:
            chunks.append("".join(current))
            current = []
    chunks.append("".join(current))
    return chunks


def test_every_unicode_scalar_encodes_like_predecessor() -> None:
    """Exhaustive over all 1,112,064 scalars, as value, key and list item."""

    for chunk in _scalar_value_chunks():
        for shape in ({"k": chunk}, {chunk: 1}, [chunk], {"k": [chunk, {"n": chunk}]}):
            assert canonical_json_bytes(shape) == _oracle_canonical_json_bytes(shape)


@pytest.mark.parametrize(
    "text",
    [
        "\x7f",
        "a\x7fb",
        "\\u007f",  # backslash-u text, not DEL
        "\\ud800",  # backslash-u text, not a surrogate
        "\ud000\ud7ff",  # Hangul: spelled \ud0xx..\ud7xx, must not take a wrong route
        "\U00010000\x7f\ud7ff",
        "\\",
        '"',
    ],
)
def test_escape_route_boundaries_match_predecessor(text: str) -> None:
    for shape in ({"k": text}, {text: 1}, [text], text):
        _assert_same(shape, canonical_json_bytes, _oracle_canonical_json_bytes)


def _oracle_leaf(value: Any) -> str:
    # Same caller depth as roots.leaf_hash; the oracle owns only the encoding.
    h = hashlib.sha256()
    h.update(b"lawvm:d\x00")
    h.update(_oracle_canonical_json_bytes(value))
    return "sha256:" + h.hexdigest()


_CONSUMERS = [
    (canonical_json_bytes, _oracle_canonical_json_bytes),
    (partial(roots.leaf_hash, "d"), _oracle_leaf),
    (timeline_identity_hash, _oracle_timeline_hash),
    (timeline_identity_hex_digest, _oracle_timeline_hex),
]
_CONSUMER_IDS = ["encoder", "leaf_hash", "timeline_hash", "timeline_hex"]


def _formatting_body(mode: str) -> Any:
    calls = 0

    class Key(str):
        def __format__(self, spec: str) -> str:
            nonlocal calls
            if mode == "raising":
                raise RuntimeError("key format called")
            if mode == "mutating":
                child.clear()
                return str(self)
            calls += 1
            return f"call{calls}"

    child = [1]
    if mode == "stateful":
        return {Key("outer"): {Key("inner"): 1.5}}
    return {Key("k"): child if mode == "mutating" else 1}


@pytest.mark.parametrize(("production", "oracle"), _CONSUMERS, ids=_CONSUMER_IDS)
@pytest.mark.parametrize("mode", ["raising", "mutating", "stateful"])
def test_key_formatting_hooks_preserve_bytes_hashes_and_error_order(
    production: Any, oracle: Any, mode: str,
) -> None:
    got = _outcome(lambda: production(_formatting_body(mode)))
    want = _outcome(lambda: oracle(_formatting_body(mode)))
    assert got == want
    if production is canonical_json_bytes:
        if mode == "mutating":
            assert got == ("ok", b'{"k":[]}')
        elif mode == "stateful":
            assert got[0] == "raise" and "<root>.call1.call2 " in got[1][2]
        else:
            assert got == ("raise", ("builtins", "RuntimeError", "key format called"))


@pytest.mark.parametrize(
    ("production", "oracle"),
    [
        (require_exact_timeline_identity_projection, _oracle_timeline_projection),
        (timeline_identity_hash, _oracle_timeline_hash),
        (timeline_identity_hex_digest, _oracle_timeline_hex),
    ],
    ids=["validator", "timeline_hash", "timeline_hex"],
)
@pytest.mark.parametrize("mode", ["raising", "mutating", "stateful"])
def test_path_formatting_hooks_keep_eager_timeline_evaluation(
    production: Any, oracle: Any, mode: str,
) -> None:
    is_validator = production is require_exact_timeline_identity_projection

    def invoke(fn: Any) -> Any:
        body = {"k": [1]}
        calls: list[str] = []

        class Path(str):
            def __format__(self, spec: str) -> str:
                if mode == "raising":
                    raise RuntimeError("path format called")
                calls.append(spec)
                if mode == "mutating":
                    body["k"].clear()
                return f"call{len(calls)}"

        result = fn(body, path=Path("p"))
        return (result is body if is_validator else result), calls, body

    assert _outcome(lambda: invoke(production)) == _outcome(lambda: invoke(oracle))


def test_supplied_timeline_item_reader_keeps_its_effects() -> None:
    def invoke(fn: Any) -> Any:
        body = {"k": [1]}

        def items(value: Any) -> Any:
            body["k"].clear()
            return dict.items(value)

        return fn(body, path="p", _dict_items=items)

    assert invoke(require_exact_timeline_identity_projection) == invoke(_oracle_timeline_projection) == {"k": []}


def _nested(kind: str, leaf: Any, depth: int) -> Any:
    for _ in range(depth):
        leaf = [leaf] if kind == "list" else {"k": leaf} if kind == "dict" else (leaf,)
    return leaf


def _nested_bytes(kind: str, leaf: str, depth: int) -> bytes:
    opening = b'{"k":' if kind == "dict" else b"["
    closing = b"}" if kind == "dict" else b"]"
    return opening * depth + (b'"x"' if leaf == "str" else b"0") + closing * depth


@pytest.mark.parametrize("reserved", [False, True], ids=["normal", "reserved"])
@pytest.mark.parametrize("kind", ["list", "dict", "tuple"])
@pytest.mark.parametrize(("production", "oracle"), _CONSUMERS, ids=_CONSUMER_IDS)
def test_recursion_boundary_keeps_typed_failures_and_declared_success(
    production: Any, oracle: Any, kind: str, reserved: bool,
) -> None:
    def invoke(fn: Any, value: Any) -> Any:
        if reserved:
            return run_with_reserved_frame_stack(fn, value)
        return fn(value)

    admitted_beyond_walk = 0
    typed_failures = 0
    for leaf_name, leaf in [("int", 0), ("str", "x"), ("float", 1.5), ("surrogate", "\ud800")]:
        for depth in range(sys.getrecursionlimit() - 90, sys.getrecursionlimit() + 8):
            value = _nested(kind, leaf, depth)
            got = _outcome(lambda value=value: invoke(production, value))
            want = _outcome(lambda value=value: invoke(oracle, value))
            if want[0] == "raise" and want[1][1] == "CanonicalJsonError":
                typed_failures += 1
            if got == want:
                continue
            # Only exact, valid trees whose predecessor walk exhausted the
            # Python stack may become successes. Never relax typed refusals.
            assert kind in {"dict", "list"} and leaf_name in {"int", "str"}
            assert want == ("raise", ("builtins", "RecursionError", "maximum recursion depth exceeded"))
            assert got[0] == "ok"
            encoded = _nested_bytes(kind, leaf_name, depth)
            if production is canonical_json_bytes:
                expected: Any = encoded
            else:
                prefix = b"lawvm:d\x00" if production is _CONSUMERS[1][0] else b""
                digest = hashlib.sha256(prefix + encoded).hexdigest()
                expected = digest if production is timeline_identity_hex_digest else "sha256:" + digest
            assert got[1] == expected
            admitted_beyond_walk += 1
    if kind != "tuple":
        assert admitted_beyond_walk > 0
        assert typed_failures > 0


@pytest.mark.parametrize("reserved", [False, True], ids=["normal", "reserved"])
@pytest.mark.parametrize("kind", ["list", "dict"])
def test_projection_validator_admits_1500_exact_containers(kind: str, reserved: bool) -> None:
    value = _nested(kind, 0, 1500)
    for fn in (require_exact_timeline_identity_projection, _oracle_timeline_projection):
        if reserved:
            assert run_with_reserved_frame_stack(fn, value, path="p") is value
        else:
            assert fn(value, path="p") is value


@pytest.mark.parametrize("kind", ["list", "dict"])
def test_cyclic_encoder_retains_predecessor_exception(kind: str) -> None:
    value: Any = [] if kind == "list" else {}
    if kind == "list":
        value.append(value)
    else:
        value["k"] = value
    _assert_same(value, canonical_json_bytes, _oracle_canonical_json_bytes)
    _assert_same(value, _CONSUMERS[1][0], _oracle_leaf)


def _cycle_cases() -> list[tuple[str, Any, str]]:
    self_list: list[Any] = []
    self_list.append(self_list)
    self_dict: dict[str, Any] = {}
    self_dict["self"] = self_dict

    left_list: list[Any] = []
    right_list: list[Any] = []
    left_list.append(right_list)
    right_list.append(left_list)

    left_dict: dict[str, Any] = {}
    right_dict: dict[str, Any] = {}
    left_dict["right"] = right_dict
    right_dict["left"] = left_dict

    mixed_mapping: dict[str, Any] = {"list": []}
    mixed_list = mixed_mapping["list"]
    assert isinstance(mixed_list, list)
    mixed_list.append(mixed_mapping)

    return [
        ("self-list", self_list, "timeline.identity[0]"),
        ("self-dict", self_dict, "timeline.identity.self"),
        ("mutual-list", left_list, "timeline.identity[0][0]"),
        ("mutual-dict", left_dict, "timeline.identity.right.left"),
        ("mixed", mixed_mapping, "timeline.identity.list[0]"),
    ]


@pytest.mark.parametrize(
    ("consumer", "path"),
    [
        (require_exact_timeline_identity_projection, "timeline.identity"),
        (timeline_identity_hash, "timeline.identity"),
        (timeline_identity_hex_digest, "timeline.identity"),
    ],
    ids=["validator", "timeline-hash", "timeline-hex"],
)
@pytest.mark.parametrize(
    ("case_name", "value", "cycle_path"),
    _cycle_cases(),
    ids=lambda case: case[0] if isinstance(case, tuple) else str(case),
)
def test_timeline_identity_public_consumers_refuse_cycles(
    consumer: Any,
    path: str,
    case_name: str,
    value: Any,
    cycle_path: str,
) -> None:
    del case_name
    with pytest.raises(timeline_identity_module.TimelineIdentityProjectionError) as raised:
        if consumer is require_exact_timeline_identity_projection:
            consumer(value, path=path)
        else:
            consumer(value)
    assert str(raised.value) == (
        f"{TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID}: "
        f"{cycle_path} must be an acyclic JSON tree"
    )


def test_cycle_refusal_keeps_first_walk_violation() -> None:
    cycle: list[Any] = []
    cycle.append(cycle)

    with pytest.raises(timeline_identity_module.TimelineIdentityProjectionError) as raised:
        timeline_identity_hash([1.5, cycle])
    assert str(raised.value) == (
        "core.timeline.identity_projection_scalar_shape.v1: "
        "timeline.identity[0] must be an exact JSON scalar, list, or mapping"
    )

    with pytest.raises(timeline_identity_module.TimelineIdentityProjectionError) as raised:
        timeline_identity_hash([cycle, 1.5])
    assert str(raised.value) == (
        f"{TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID}: "
        "timeline.identity[0][0] must be an acyclic JSON tree"
    )


def test_cycle_refusal_preserves_injected_projection_error_signature() -> None:
    value: list[Any] = []
    value.append(value)
    calls: list[tuple[str, str]] = []

    def projection_error(*, path: str, expected: str) -> Any:
        calls.append((path, expected))
        raise RuntimeError("custom projection refusal")

    with pytest.raises(RuntimeError, match="custom projection refusal"):
        require_exact_timeline_identity_projection(
            value,
            path="timeline.identity",
            _projection_error=projection_error,
        )
    assert calls == [("timeline.identity[0]", "an acyclic JSON tree")]


def test_cycle_default_uses_captured_nominal_error(monkeypatch: pytest.MonkeyPatch) -> None:
    value: list[Any] = []
    value.append(value)

    def replacement(**_kwargs: Any) -> Any:
        raise AssertionError("the captured default must remain the owner")

    monkeypatch.setattr(timeline_identity_module, "timeline_identity_projection_error", replacement)
    with pytest.raises(timeline_identity_module.TimelineIdentityProjectionError) as raised:
        timeline_identity_module.require_exact_timeline_identity_projection(
            value,
            path="timeline.identity",
        )
    assert str(raised.value) == (
        f"{TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID}: "
        "timeline.identity[0] must be an acyclic JSON tree"
    )


def test_cycle_refusal_preserves_path_formatting() -> None:
    value: list[Any] = []
    value.append(value)
    calls: list[str] = []

    class Path(str):
        def __format__(self, spec: str) -> str:
            calls.append(spec)
            return "formatted"

    with pytest.raises(timeline_identity_module.TimelineIdentityProjectionError) as raised:
        timeline_identity_hash(value, path=Path("timeline.identity"))
    assert str(raised.value) == (
        f"{TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID}: "
        "formatted[0] must be an acyclic JSON tree"
    )
    assert calls == [""]


def test_cycle_refusal_preserves_supplied_item_reader() -> None:
    value: dict[str, Any] = {}
    value["self"] = value
    calls: list[dict[str, Any]] = []

    def items(mapping: dict[str, Any]) -> Any:
        calls.append(mapping)
        return dict.items(mapping)

    with pytest.raises(timeline_identity_module.TimelineIdentityProjectionError) as raised:
        require_exact_timeline_identity_projection(
            value,
            path="timeline.identity",
            _dict_items=items,
        )
    assert str(raised.value) == (
        f"{TIMELINE_IDENTITY_PROJECTION_CYCLE_RULE_ID}: "
        "timeline.identity.self must be an acyclic JSON tree"
    )
    assert calls == [value]


def test_shared_nested_containers_are_not_cycles() -> None:
    shared: dict[str, Any] = {"leaf": ["x", 0]}
    value = [shared, {"nested": shared}, shared]
    for production, oracle in _CONSUMERS[2:]:
        _assert_same(value, production, oracle)


def test_shared_exact_containers_retain_supported_bytes() -> None:
    child = {"k": ["x", 0]}
    value = [child, child]
    for production, oracle in _CONSUMERS:
        _assert_same(value, production, oracle)


def test_default_timeline_identity_admits_one_exact_tree_scan() -> None:
    value = {"a": [1, {"b": "x"}], "c": True}
    calls = 0
    exact_tree_code = is_exact_json_tree.__code__
    previous = sys.getprofile()

    def profile(frame: Any, event: str, _arg: Any) -> None:
        nonlocal calls
        if event == "call" and frame.f_code is exact_tree_code:
            calls += 1

    sys.setprofile(profile)
    try:
        actual = timeline_identity_hash(value)
    finally:
        sys.setprofile(previous)

    assert actual == _oracle_timeline_hash(value)
    assert calls == 1


def test_custom_identity_callables_remain_the_live_boundary() -> None:
    value = {"a": [1]}
    calls: list[str] = []

    def validate(body: Any, *, path: str) -> Any:
        calls.append(f"validate:{path}")
        body["a"].clear()
        return body

    def encode(body: Any) -> bytes:
        calls.append(f"encode:{body!r}")
        return b"custom"

    class Digest:
        def hexdigest(self) -> str:
            calls.append("hex")
            return "ab" * 32

    def digest(payload: bytes) -> Digest:
        assert payload == b"custom"
        calls.append("digest")
        return Digest()

    assert (
        timeline_identity_hash(
            value,
            _validate_projection=validate,
            _canonical_json_bytes=encode,
            _sha256=digest,
        )
        == "sha256:" + ("ab" * 32)
    )
    assert calls == ["validate:timeline.identity", "encode:{'a': []}", "digest", "hex"]


def _at_ambient_depth(fn: Any, value: Any, depth: int) -> Any:
    if depth:
        return _at_ambient_depth(fn, value, depth - 1)
    return fn(value)


@pytest.mark.parametrize("reserved", [False, True], ids=["normal", "reserved"])
@pytest.mark.parametrize(
    ("production", "oracle"),
    _CONSUMERS + [
        (partial(require_exact_timeline_identity_projection, path="p"),
         partial(_oracle_timeline_projection, path="p")),
    ],
    ids=_CONSUMER_IDS + ["validator"],
)
def test_ambient_recursion_keeps_predecessor_results_and_errors(
    production: Any, oracle: Any, reserved: bool,
) -> None:
    def invoke(fn: Any, value: Any, depth: int) -> Any:
        if reserved:
            return run_with_reserved_frame_stack(_at_ambient_depth, fn, value, depth)
        return _at_ambient_depth(fn, value, depth)

    for value in (None, 0, "x", [], {}, 1.5, "\ud800"):
        for depth in range(sys.getrecursionlimit() - 90, sys.getrecursionlimit() + 2):
            got = _outcome(lambda value=value, depth=depth: invoke(production, value, depth))
            want = _outcome(lambda value=value, depth=depth: invoke(oracle, value, depth))
            assert got == want, (value, depth, got, want)
