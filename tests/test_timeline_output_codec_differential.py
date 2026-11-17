"""Differential test of the checker's canonical-codec helpers.

``_PREDECESSOR`` below is a frozen copy of the per-character implementations
that preceded the C-speed string-method versions in
``lawvm.core.timeline_output_verification``.  It is the reference oracle: the
live helpers must return the same bytes/values and raise the same failure
(code, path, detail) on every generated input.
"""

import json as _json
import random
from typing import Any, Never

import pytest

from lawvm.core import timeline_output_verification as live
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationDisagreementCode as Code,
)

_Failure = live._VerificationFailure


def _fail(code: Code, path: str, detail: str) -> Never:
    raise _Failure(code=code, path=path, detail=detail)


class _PREDECESSOR:
    @staticmethod
    def reject_float(_value: str) -> Never:
        _fail(Code.PRIMITIVE_SPECIES, "canonical_json", "floating-point values are not canonical primitives")

    @staticmethod
    def reject_constant(_value: str) -> Never:
        _fail(Code.PRIMITIVE_SPECIES, "canonical_json", "non-finite numeric constants are not canonical primitives")

    @staticmethod
    def pairs_to_mapping(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if type(key) is not str:
                _fail(Code.PRIMITIVE_SPECIES, "canonical_json.<key>", "mapping keys must be exact strings")
            if key in result:
                _fail(Code.CANONICAL_ENCODING, f"canonical_json.{key}", "duplicate mapping key")
            result[key] = value
        return result

    @staticmethod
    def require_scalar_string(value: str, *, path: str) -> None:
        for index, character in enumerate(value):
            code_point = ord(character)
            if 0xD800 <= code_point <= 0xDFFF:
                _fail(
                    Code.CANONICAL_ENCODING,
                    f"{path}[{index}]",
                    f"Unicode surrogate code point U+{code_point:04X} is forbidden",
                )

    @staticmethod
    def escape_non_ascii_bmp(value: str) -> str:
        return "".join(
            f"\\u{ord(character):04x}" if 0x80 <= ord(character) <= 0xFFFF else character for character in value
        )

    @classmethod
    def require_exact_primitive(cls, value: Any, *, path: str) -> None:
        pending: list[tuple[Any, str]] = [(value, path)]
        while pending:
            candidate, candidate_path = pending.pop()
            candidate_type = type(candidate)
            if isinstance(candidate, str):
                if candidate_type is not str:
                    _fail(
                        Code.PRIMITIVE_SPECIES, candidate_path, "string primitives must use the exact builtin species"
                    )
                cls.require_scalar_string(candidate, path=candidate_path)
                continue
            if candidate is None or candidate_type in {int, bool}:
                continue
            if type(candidate) is list:
                pending.extend(
                    (nested, f"{candidate_path}[{index}]") for index, nested in reversed(tuple(enumerate(candidate)))
                )
                continue
            if type(candidate) is dict:
                for key, nested in candidate.items():
                    if type(key) is not str:
                        _fail(Code.PRIMITIVE_SPECIES, f"{candidate_path}.<key>", "mapping keys must be exact strings")
                    cls.require_scalar_string(key, path=f"{candidate_path}.<key>")
                    pending.append((nested, f"{candidate_path}.{key}"))
                continue
            _fail(Code.PRIMITIVE_SPECIES, candidate_path, "value is not an exact immutable JSON primitive species")

    @classmethod
    def canonical_bytes(cls, value: Any) -> bytes:
        cls.require_exact_primitive(value, path="canonical_json")
        try:
            encoded = _json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (RecursionError, ValueError) as exc:
            _fail(Code.CANONICAL_ENCODING, "canonical_json", f"canonical encoding failed: {type(exc).__name__}")
        return cls.escape_non_ascii_bmp(encoded).encode("utf-8")

    @classmethod
    def decode(cls, preimage: bytes, *, path: str) -> Any:
        if type(preimage) is not bytes:
            _fail(Code.PRIMITIVE_SPECIES, path, "canonical preimage must be exact bytes")
        try:
            text = preimage.decode("utf-8")
        except UnicodeDecodeError as exc:
            _fail(Code.CANONICAL_ENCODING, path, f"preimage is not UTF-8: {exc}")
        try:
            decoded = _json.loads(
                text,
                object_pairs_hook=cls.pairs_to_mapping,
                parse_float=cls.reject_float,
                parse_constant=cls.reject_constant,
            )
        except _Failure:
            raise
        except _json.JSONDecodeError as exc:
            _fail(Code.CANONICAL_ENCODING, path, f"preimage is not JSON: {exc.msg}")
        except (RecursionError, ValueError) as exc:
            _fail(Code.CANONICAL_ENCODING, path, f"JSON primitive decoding failed: {type(exc).__name__}")
        cls.require_exact_primitive(decoded, path=path)
        if cls.canonical_bytes(decoded) != preimage:
            _fail(Code.CANONICAL_ENCODING, path, "preimage is not the canonical byte encoding")
        return decoded


class _StrSub(str):
    pass


class _IntSub(int):
    pass


class _ListSub(list):  # type: ignore[type-arg]
    pass


class _DictSub(dict):  # type: ignore[type-arg]
    pass


_STRINGS = [
    "",
    "abc",
    "a b\tc\n",
    "\x7f",
    '\x00\x1f"\\/\b\f\r',
    "\\ud83d literal backslash text",
    "\\ud83d\\ude00",
    "\\\U0001f600",
    "\x80",
    "\xa0",
    "\xa7 3",
    "pyk\xe4l\xe4 \xe4\xf6",
    "߿ࠀ",
    "￿",
    "￾",
    "퟿",
    "",
    "\U00010000",
    "\U0001f600 tail",
    "\U0010ffff",
    "mix \xe4 \U0001f600 € z",
    "\ud800",
    "ok\udc00",
    "\udfff",
    "\xe4\U0001f600",
    "a" * 50 + "\ud801" + "b" * 5,
    "x\ud800y\udc00z",
]


def _random_primitive(rng: random.Random, depth: int) -> Any:
    kind = rng.randrange(10 if depth < 4 else 5)
    if rng.random() < 0.03:
        return rng.choice([_StrSub("s"), _StrSub("\xe4"), 1.5, (1,), _IntSub(2), _ListSub(), _DictSub(), b"b", {1: 2}])
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.randrange(-5, 10**12)
    if kind in (3, 4):
        return rng.choice(_STRINGS)
    if kind in (5, 6, 7):
        return [_random_primitive(rng, depth + 1) for _ in range(rng.randrange(0, 5))]
    return {
        rng.choice(_STRINGS) + str(rng.randrange(3)): _random_primitive(rng, depth + 1)
        for _ in range(rng.randrange(0, 5))
    }


def _outcome(fn: Any, *args: Any, **kwargs: Any) -> tuple[str, Any]:
    try:
        return ("ok", fn(*args, **kwargs))
    except _Failure as failure:
        return ("fail", (failure.code, failure.path, failure.detail))


def _assert_same(live_fn: Any, ref_fn: Any, *args: Any, **kwargs: Any) -> None:
    assert _outcome(live_fn, *args, **kwargs) == _outcome(ref_fn, *args, **kwargs)


@pytest.mark.parametrize("value", _STRINGS)
def test_scalar_string_and_escape_match_predecessor(value: str) -> None:
    _assert_same(live._require_scalar_string, _PREDECESSOR.require_scalar_string, value, path="p.q")
    assert live._escape_non_ascii_bmp(value) == _PREDECESSOR.escape_non_ascii_bmp(value)


def test_escape_covers_every_bmp_boundary_and_leaves_astral_literal() -> None:
    for code_point in (
        0x7F,
        0x80,
        0xFF,
        0x100,
        0x7FF,
        0x800,
        0xD7FF,
        0xD800,
        0xDFFF,
        0xE000,
        0xFFFF,
        0x10000,
        0x10FFFF,
    ):
        text = f"a{chr(code_point)}b"
        assert live._escape_non_ascii_bmp(text) == _PREDECESSOR.escape_non_ascii_bmp(text)
    assert live._escape_non_ascii_bmp("\U0001f600") == "\U0001f600"
    assert live._escape_non_ascii_bmp("\xe4￿") == "\\u00e4\\uffff"


def test_exact_primitive_and_canonical_bytes_match_predecessor_on_generated_corpus() -> None:
    rng = random.Random(20261117)
    failures = 0
    for _ in range(12000):
        value = _random_primitive(rng, 0)
        _assert_same(live._require_exact_primitive, _PREDECESSOR.require_exact_primitive, value, path="root")
        _assert_same(live._canonical_bytes, _PREDECESSOR.canonical_bytes, value)
        failures += _outcome(live._canonical_bytes, value)[0] == "fail"
    assert 0 < failures < 12000  # both branches exercised


def test_first_failure_order_is_preserved() -> None:
    # Lists forward, mappings in reverse insertion order, keys before values.
    cases: list[Any] = [
        [["\ud800"], "\udc00"],
        [{"a": "\ud800", "b": "\ud801"}],
        {"a": "\ud800", "b": ["x", _StrSub("y")], "c": 1.5},
        {"k\ud800": {"inner": _StrSub("z")}, "m": "\udc00"},
        {"a": [_ListSub()], "b": [{"c": ("t",)}]},
        [1.5, "\ud800"],
        [{"x": 1.5}, {"y": "\ud800"}],
        {"b": {"x": 1.5}, "a": {"y": "\ud800"}},
    ]
    for value in cases:
        _assert_same(live._require_exact_primitive, _PREDECESSOR.require_exact_primitive, value, path="root")
        _assert_same(live._canonical_bytes, _PREDECESSOR.canonical_bytes, value)


def test_non_exact_species_match_predecessor() -> None:
    cases: list[Any] = [
        _StrSub("abc"),
        _StrSub("\xe4"),
        {"k": _StrSub("v")},
        {_StrSub("k"): 1},
        {1: "v"},
        {"a": {2: 3}},
        [_IntSub(3)],
        _ListSub([1]),
        _DictSub(a=1),
        (1, 2),
        b"bytes",
        1.5,
        float("nan"),
        {"a": float("inf")},
        {1, 2},
        [None, True, False, 0, -1, 10**30, "x", [], {}],
    ]
    for value in cases:
        _assert_same(live._require_exact_primitive, _PREDECESSOR.require_exact_primitive, value, path="root.x")
        _assert_same(live._canonical_bytes, _PREDECESSOR.canonical_bytes, value)


def test_deep_nesting_matches_predecessor() -> None:
    deep: Any = "leaf"
    for _ in range(5000):
        deep = [deep]
    _assert_same(live._require_exact_primitive, _PREDECESSOR.require_exact_primitive, deep, path="r")
    _assert_same(live._canonical_bytes, _PREDECESSOR.canonical_bytes, deep)
    deep_bad: Any = "\ud800"
    for _ in range(300):
        deep_bad = {"k": [deep_bad]}
    _assert_same(live._require_exact_primitive, _PREDECESSOR.require_exact_primitive, deep_bad, path="r")


def _preimages() -> list[Any]:
    rng = random.Random(7)
    cases: list[Any] = []
    for _ in range(1500):
        try:
            cases.append(_PREDECESSOR.canonical_bytes(_random_primitive(rng, 0)))
        except _Failure:
            continue
    cases += [
        b'{"a":1,"a":2}',
        b'{"a":{"b":1,"b":2}}',
        b'{"b":1,"a":2}',
        b'{"a": 1}',
        b"[1.5]",
        b"[1e3]",
        b"[NaN]",
        b"[Infinity]",
        b'["\\ud800"]',
        b'{"\\udc00":1}',
        b'["\xc3\xa4"]',
        b'["\\u00e4"]',
        b'["\\u00E4"]',
        b'["\\ud83d\\ude00"]',
        b'["\xf0\x9f\x98\x80"]',
        b"\xff\xfe",
        b"[1,",
        b"",
        b"[" * 100000,
        bytearray(b"[1]"),
        "[1]",
        None,
        b" [1]",
        b'"\x7f"',
        b'"\\u007f"',
    ]
    return cases


def test_decode_matches_predecessor_on_generated_and_hostile_preimages() -> None:
    cases = _preimages()
    oks = 0
    for preimage in cases:
        _assert_same(live._decode, _PREDECESSOR.decode, preimage, path="pre.image")
        oks += _outcome(live._decode, preimage, path="pre.image")[0] == "ok"
    assert 0 < oks < len(cases)


def test_pairs_to_mapping_matches_predecessor() -> None:
    cases: list[Any] = [
        [],
        [("a", 1), ("b", 2)],
        [("a", 1), ("a", 2)],
        [("a", 1), ("b", 2), ("b", 3), ("a", 4)],
        [(1, 1)],
        [("a", 1), (_StrSub("b"), 1)],
        [("\ud800", 1), ("\ud800", 2)],
    ]
    for pairs in cases:
        _assert_same(live._pairs_to_mapping, _PREDECESSOR.pairs_to_mapping, pairs)


def _forging_meta(target: type) -> type:
    """Metaclass whose classes hash and compare equal to ``target``.

    Set/dict membership on such a type object succeeds as if it were
    ``target``, so only identity-based type tests refuse it.
    """

    class _Forger(type):
        def __hash__(cls) -> int:
            return hash(target)

        def __eq__(cls, other: object) -> bool:
            return other is target or type.__eq__(cls, other)

    return _Forger


def _forged_str() -> type:
    class S(str, metaclass=_forging_meta(str)):
        pass

    return S


def _forged_list() -> type:
    class L(list, metaclass=_forging_meta(list)):  # type: ignore[type-arg]
        pass

    return L


def _forged_dict() -> type:
    class D(dict, metaclass=_forging_meta(dict)):  # type: ignore[type-arg]
        pass

    return D


def _forged_int() -> type:
    class I(int, metaclass=_forging_meta(int)):  # noqa: E742
        pass

    return I


def _forged_bool_like() -> type:
    class B(int, metaclass=_forging_meta(bool)):
        pass

    return B


def _forged_other(target: type) -> type:
    class X(metaclass=_forging_meta(target)):
        pass

    return X


def test_metaclass_equal_non_exact_types_are_refused_like_the_predecessor() -> None:
    s_cls, l_cls, d_cls = _forged_str(), _forged_list(), _forged_dict()
    cases: list[Any] = [
        ["a", s_cls("b")],
        [s_cls("b")],
        [s_cls("\xe4")],
        {s_cls("k"): 1},
        {"k": s_cls("b")},
        {"ok": "fine", "k": [s_cls("b")]},
        [1, l_cls([1.5])],
        [1, l_cls([])],
        {"a": d_cls(x=1)},
        [d_cls()],
        [_forged_other(str)()],
        [_forged_other(list)()],
        {"k": _forged_other(dict)()},
        [None, "a", _forged_other(str)()],
    ]
    for value in cases:
        outcome = _outcome(live._canonical_bytes, value)
        assert outcome[0] == "fail", value
        assert outcome[1][0] is Code.PRIMITIVE_SPECIES
        _assert_same(live._require_exact_primitive, _PREDECESSOR.require_exact_primitive, value, path="root")
        _assert_same(live._canonical_bytes, _PREDECESSOR.canonical_bytes, value)


def test_metaclass_equal_int_and_bool_are_refused_where_the_predecessor_accepted_them() -> None:
    # Stated, intended divergence: the predecessor tested ``type in {int, bool}``,
    # which a forged ``__eq__``/``__hash__`` satisfies.  The live helpers are
    # strictly tighter and refuse with the named species failure.
    for cls in (_forged_int(), _forged_bool_like()):
        for value in ([cls(5)], {"k": cls(5)}, [1, [cls(5)]]):
            assert _outcome(_PREDECESSOR.require_exact_primitive, value, path="root")[0] == "ok"
            outcome = _outcome(live._require_exact_primitive, value, path="root")
            assert outcome[0] == "fail"
            assert outcome[1][0] is Code.PRIMITIVE_SPECIES
            assert outcome[1][2] == "value is not an exact immutable JSON primitive species"


def test_escape_table_stays_bounded_to_the_bmp_and_leaves_astral_literal() -> None:
    astral = "".join(chr(code_point) for code_point in range(0x10000, 0x10000 + 5000))
    assert live._escape_non_ascii_bmp(astral + "\xe4") == astral + "\\u00e4"
    assert all(code_point <= 0xFFFF for code_point in live._BMP_ESCAPE_TABLE)
