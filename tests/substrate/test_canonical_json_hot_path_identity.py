"""Byte-and-diagnostic identity of the canonical-JSON / timeline-identity hot path.

Purpose: the production walkers in ``lawvm.substrate.canonical_json`` and
``lawvm.core.timeline_identity`` were rewritten so the success path builds no
diagnostic path strings.  This module carries a **frozen verbatim copy of the
predecessor implementation** (``_Oracle*`` below) and uses it as a reference
oracle: for every generated value the production result must equal the
predecessor result byte-for-byte, and when the predecessor raised, production
must raise the same exception type with the same message (including the path).

The oracle must not be edited to follow production: it is the pre-change
behaviour that commitment roots already depend on.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any, cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.timeline_identity import (
    TimelineIdentityProjectionError,
    require_exact_timeline_identity_projection,
    timeline_identity_hash,
)
from lawvm.substrate import roots
from lawvm.substrate.canonical_json import CanonicalJsonError, canonical_json_bytes

# --------------------------------------------------------------------------
# Frozen predecessor (reference oracle). Do not modify.
# --------------------------------------------------------------------------

_ORACLE_SURROGATE = compile_classifier_regex(
    r"[\uD800-\uDFFF]", classifier_id="canonical_json_hot_path_oracle_surrogate"
)
_ORACLE_TABLE = str.maketrans(
    {code_point: f"\\u{code_point:04x}" for code_point in range(0x80, 0x10000)}
)


def _oracle_require_scalar_string(value: str, *, path: str) -> None:
    if value.isascii():
        return
    match = _ORACLE_SURROGATE.search(value)
    if match is None:
        return
    index = match.start()
    code_point = ord(value[index])
    raise CanonicalJsonError(
        "Unicode surrogate code point "
        f"U+{code_point:04X} is forbidden at {path}[{index}]; "
        "canonical JSON admits Unicode scalar values only"
    )


def _oracle_reject_non_canonical(obj: object, path: str = "<root>") -> bool:
    obj_type = type(obj)
    if obj_type is str:
        _oracle_require_scalar_string(cast(str, obj), path=path)
        return False
    if obj is None or obj_type is bool:
        return False
    if obj_type is float:
        raise CanonicalJsonError(
            f"float is forbidden in a hashed object at {path} "
            f"(value {obj!r}); §1.4 — dates are ISO strings, no floats"
        )
    if obj_type is int:
        return False
    if obj_type is dict:
        needs_copy = False
        for key, value in cast(dict[object, object], obj).items():
            if not isinstance(key, str):
                raise CanonicalJsonError(
                    f"non-string mapping key of type {type(key).__name__} at {path}; "
                    "§1.4 requires string keys"
                )
            _oracle_require_scalar_string(key, path=f"{path}.<key>")
            needs_copy = _oracle_reject_non_canonical(value, f"{path}.{key}") or needs_copy
        return needs_copy
    if obj_type is list or obj_type is tuple:
        needs_copy = False
        for index, value in enumerate(cast(Sequence[object], obj)):
            needs_copy = _oracle_reject_non_canonical(value, f"{path}[{index}]") or needs_copy
        return needs_copy
    if isinstance(obj, str):
        _oracle_require_scalar_string(obj, path=path)
        return False
    if isinstance(obj, bool):
        return False
    if isinstance(obj, float):
        raise CanonicalJsonError(
            f"float is forbidden in a hashed object at {path} "
            f"(value {obj!r}); §1.4 — dates are ISO strings, no floats"
        )
    if type(obj) is int:
        return False
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise CanonicalJsonError(
                    f"non-string mapping key of type {type(key).__name__} at {path}; "
                    "§1.4 requires string keys"
                )
            _oracle_require_scalar_string(key, path=f"{path}.<key>")
            _oracle_reject_non_canonical(value, f"{path}.{key}")
        return True
    if isinstance(obj, (list, tuple)):
        needs_copy = False
        for index, value in enumerate(obj):
            needs_copy = _oracle_reject_non_canonical(value, f"{path}[{index}]") or needs_copy
        return needs_copy
    raise CanonicalJsonError(
        f"value of type {type(obj).__name__} is not canonical-JSON at {path}; §1.4"
    )


def _oracle_canonical_json_bytes(obj: Any) -> bytes:
    needs_copy = _oracle_reject_non_canonical(obj)

    def _json_encoder_value(value: Any) -> Any:
        value_type = type(value)
        if value_type is dict:
            return {key: _json_encoder_value(inner) for key, inner in value.items()}
        if value_type is list or value_type is tuple:
            return [_json_encoder_value(inner) for inner in value]
        if value_type is str or value is None or value_type is bool or value_type is int:
            return value
        if isinstance(value, Mapping):
            return {key: _json_encoder_value(inner) for key, inner in value.items()}
        return value

    try:
        encoded = json.dumps(
            _json_encoder_value(obj) if needs_copy else obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except ValueError as exc:
        raise CanonicalJsonError(
            f"value is not canonical-JSON (encoder rejected it): {exc}"
        ) from exc
    if not encoded.isascii():
        encoded = encoded.translate(_ORACLE_TABLE)
    return encoded.encode("utf-8")


def _oracle_timeline_projection(value: Any, *, path: str) -> Any:
    pending: list[tuple[Any, str, bool]] = [(value, path, False)]
    while pending:
        candidate, candidate_path, is_mapping_key = pending.pop()
        if is_mapping_key:
            if type(candidate) is not str:
                raise TimelineIdentityProjectionError(
                    f"core.timeline.identity_projection_scalar_shape.v1: "
                    f"{candidate_path} must be an exact str"
                )
            continue
        candidate_type = type(candidate)
        if candidate is None or candidate_type in {str, int, bool}:
            continue
        if candidate_type is list:
            pending.extend(
                (nested, f"{candidate_path}[{index}]", False)
                for index, nested in reversed(tuple(enumerate(candidate)))
            )
            continue
        if candidate_type is dict:
            for key, nested in reversed(tuple(dict.items(candidate))):
                pending.append((nested, f"{candidate_path}.{key}", False))
                pending.append((key, f"{candidate_path}.<key>", True))
            continue
        raise TimelineIdentityProjectionError(
            f"core.timeline.identity_projection_scalar_shape.v1: "
            f"{candidate_path} must be an exact JSON scalar, list, or mapping"
        )
    return value


def _oracle_timeline_hash(body: Any, *, path: str = "timeline.identity") -> str:
    projection = _oracle_timeline_projection(body, path=path)
    return "sha256:" + hashlib.sha256(_oracle_canonical_json_bytes(projection)).hexdigest()


# --------------------------------------------------------------------------
# Generated corpus
# --------------------------------------------------------------------------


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
    except RecursionError:
        return ("recursion", None)
    except Exception as exc:  # noqa: BLE001 - differential test compares every raise
        return ("raise", (type(exc), str(exc)))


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
