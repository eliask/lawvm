"""Pins for ``lawvm.canonical_json.v1`` (OBJECT_MODEL_AND_PACK_V0.md §1).

Determinism, historical BMP escaping, scalar-string admission,
NFC-at-construction, the
``{object_hash, object}`` wrapper round-trip + tamper detection, the
forbidden-type guard (§1.4), **byte-for-byte equality with the verified
cert-bundle ``canonical_json_bytes``** — the trust-spine drift guard — and the
S-09 equality-domain pins (retained-byte identity vs diagnostic pretty-JSON).
"""

import hashlib
import json
from typing import cast

import pytest

from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    JsonValue,
    canonical_json_bytes,
    nfc,
    semantic_hash,
    unwrap_and_verify,
    wrap_row,
)

def test_canonical_bytes_deterministic_across_key_orders() -> None:
    a = {"b": 1, "a": 2, "c": [3, 2, 1]}
    b = {"c": [3, 2, 1], "a": 2, "b": 1}
    assert canonical_json_bytes(a) == canonical_json_bytes(b)
    # Stable across repeated calls.
    assert canonical_json_bytes(a) == canonical_json_bytes(a)
    assert canonical_json_bytes(a) == b'{"a":2,"b":1,"c":[3,2,1]}'


def test_ensure_ascii_escapes_non_ascii() -> None:
    # "ä" and "§" must be \uXXXX-escaped so a non-Python checker reproduces it.
    raw = canonical_json_bytes({"t": "ä§"})
    assert b"\\u00e4" in raw
    assert b"\\u00a7" in raw
    # No raw non-ASCII byte survives.
    assert all(byte < 0x80 for byte in raw)


def test_astral_scalars_are_literal_utf8_and_round_trip() -> None:
    raw = canonical_json_bytes({"t": "😀"})

    assert raw == b'{"t":"\xf0\x9f\x98\x80"}'
    assert canonical_json_bytes(json.loads(raw)) == raw


def _historical_bmp_escape(value: str) -> str:
    """The pre-table spelling. Pins the translation table, not production code."""

    return "".join(
        f"\\u{ord(character):04x}" if 0x80 <= ord(character) <= 0xFFFF else character
        for character in value
    )


def test_bmp_escape_matches_historical_spelling_including_astral() -> None:
    scalars = "".join(
        chr(code_point)
        for code_point in range(0x80, 0x10000)
        if not 0xD800 <= code_point <= 0xDFFF
    )
    text = scalars + "😀" + "\u007f"
    payload: JsonValue = {"t": ("keep", text), "n": 1}
    expected = _historical_bmp_escape(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    ).encode("utf-8")
    assert canonical_json_bytes(payload) == expected


def test_surrogate_refusal_names_the_code_point_index() -> None:
    with pytest.raises(
        CanonicalJsonError,
        match=r"U\+D800 is forbidden at <root>\.k\[1\]",
    ):
        canonical_json_bytes({"k": "ä\ud800"})
    with pytest.raises(
        CanonicalJsonError,
        match=r"U\+DFFF is forbidden at <root>\.<key>\[0\]",
    ):
        canonical_json_bytes({"\udfff": "mapping key"})


@pytest.mark.parametrize(
    "value",
    [
        {"nested": ["safe", "\ud83d\ude00"]},
        {"\ud800": "mapping key"},
        "\udfff",
    ],
)
def test_surrogate_code_points_are_typed_refusals(value: JsonValue) -> None:
    with pytest.raises(CanonicalJsonError, match="surrogate code point"):
        canonical_json_bytes(value)


def test_semantic_hash_shape_and_value() -> None:
    obj = {"x": 1}
    expected = "sha256:" + hashlib.sha256(b'{"x":1}').hexdigest()
    assert semantic_hash(obj) == expected


def test_nfc_decomposed_and_composed_share_hash() -> None:
    # "ä" composed (U+00E4) vs decomposed ("a" + U+0308 combining diaeresis).
    composed = "\u00e4"  # ä precomposed (U+00E4)
    decomposed = "a\u0308"  # a + combining diaeresis (U+0308)
    assert composed != decomposed
    # NFC at construction collapses them; equal canonical bytes + equal hash.
    assert canonical_json_bytes({"t": nfc(composed)}) == canonical_json_bytes(
        {"t": nfc(decomposed)}
    )
    assert semantic_hash({"t": nfc(composed)}) == semantic_hash({"t": nfc(decomposed)})


def test_nfc_preserves_section_sign_and_nbsp() -> None:
    # §1.2: NFC must NOT collapse NBSP or the section sign.
    assert nfc("a§b c") == "a§b c"


def test_wrap_row_roundtrip() -> None:
    obj = {"schema": "lawvm.work.v1", "work_id": "fi:act:301/2004"}
    row = wrap_row(obj)
    assert set(row) == {"object_hash", "object"}
    assert row["object_hash"] == semantic_hash(obj)
    assert unwrap_and_verify(row) == obj


def test_wrap_row_does_not_embed_hash_in_object() -> None:
    obj = {"k": "v"}
    row = wrap_row(obj)
    assert "object_hash" not in row["object"]


def test_unwrap_detects_tamper() -> None:
    row = wrap_row({"k": "v"})
    tampered = {"object_hash": row["object_hash"], "object": {"k": "TAMPERED"}}
    with pytest.raises(CanonicalJsonError, match="mismatch"):
        unwrap_and_verify(tampered)


def test_unwrap_rejects_malformed_row() -> None:
    with pytest.raises(CanonicalJsonError, match="wrapper"):
        unwrap_and_verify({"object": {"k": "v"}})


def test_forbidden_float_rejected() -> None:
    with pytest.raises(CanonicalJsonError, match="float is forbidden"):
        canonical_json_bytes({"x": 1.5})


def test_forbidden_set_rejected() -> None:
    with pytest.raises(CanonicalJsonError, match="not canonical-JSON"):
        canonical_json_bytes({"x": {1, 2}})  # type: ignore[dict-item]


def test_bool_and_int_allowed() -> None:
    # bool is a subclass of int; both must pass and round-trip.
    raw = canonical_json_bytes({"flag": True, "n": 7, "z": None})
    assert raw == b'{"flag":true,"n":7,"z":null}'


def test_builtin_container_subclasses_keep_the_canonical_contract() -> None:
    """The exact-builtin fast path must not narrow the pre-existing surface."""

    class DictSubclass(dict[str, object]):
        pass

    class ListSubclass(list[object]):
        pass

    class TupleSubclass(tuple[object, ...]):
        pass

    value = DictSubclass(
        nested=ListSubclass([TupleSubclass((True, None, 3))]),
    )
    # ``cast`` documents the intentionally runtime-only subclass fixture; the
    # encoder still receives the same JSON-compatible object it accepted before
    # the validator fast path.
    assert canonical_json_bytes(cast(JsonValue, value)) == (
        b'{"nested":[[true,null,3]]}'
    )


def test_non_string_builtin_mapping_key_retains_typed_diagnostic() -> None:
    with pytest.raises(CanonicalJsonError, match="non-string mapping key"):
        canonical_json_bytes(cast(JsonValue, {1: "not a canonical object"}))


def test_equality_with_cert_bundle_canonical_json_bytes() -> None:
    """Trust-spine drift guard: substrate bytes == cert-bundle bytes (§1.1)."""
    from lawvm.core.certificate_hashing import canonical_json_bytes as core_cjson
    from lawvm.tools.certificate_bundle import canonical_json_bytes as cert_cjson

    cases = [
        {"a": 1, "b": "ä§", "c": [True, None, 2]},
        {"nested": {"z": "ä already composed?", "y": [1, 2, 3]}},
        ["x", "y", {"k": "v"}],
        "bare string with §",
        42,
        True,
        None,
        {"astral": "😀"},
        {"tuple": ("ä", None)},
    ]
    for case in cases:
        assert canonical_json_bytes(case) == cert_cjson(case), case
        assert canonical_json_bytes(case) == core_cjson(case), case


def test_retained_bytes_round_trip_preserves_hash_domain() -> None:
    """S-09: encode → hash → decode → re-encode keeps retained-byte identity."""
    cases: list[JsonValue] = [
        {"b": 1, "a": 2, "c": [True, None, "ä§"]},
        ["x", {"k": "v"}],
        "bare string with §",
        42,
        True,
        None,
    ]
    for case in cases:
        retained = canonical_json_bytes(case)
        digest = semantic_hash(case)
        decoded = json.loads(retained.decode("utf-8"))
        assert canonical_json_bytes(decoded) == retained, case
        assert semantic_hash(decoded) == digest, case
        assert digest == "sha256:" + hashlib.sha256(retained).hexdigest(), case


def test_diagnostic_pretty_json_is_not_commitment_domain() -> None:
    """S-09: pretty/diagnostic JSON must not equal retained commitment bytes."""
    obj: JsonValue = {"b": 1, "a": 2, "nested": {"z": [3, 2, 1]}}
    retained = canonical_json_bytes(obj)
    pretty = json.dumps(obj, ensure_ascii=True, sort_keys=True, indent=2).encode(
        "utf-8"
    )
    spaced = json.dumps(obj, ensure_ascii=True, sort_keys=True).encode("utf-8")
    assert pretty != retained
    assert spaced != retained
    assert semantic_hash(obj) == "sha256:" + hashlib.sha256(retained).hexdigest()
    assert semantic_hash(obj) != "sha256:" + hashlib.sha256(pretty).hexdigest()


@pytest.mark.parametrize("left,right,left_bytes,right_bytes", [
    (True, 1, b'true', b'1'),
    ({"field": True}, {"field": 1}, b'{"field":true}', b'{"field":1}'),
    ({"nested": [True]}, {"nested": [1]}, b'{"nested":[true]}', b'{"nested":[1]}'),
    ([True, 1], [1, True], b'[true,1]', b'[1,true]'),
])
def test_python_equality_cannot_prove_canonical_byte_identity(
    left: JsonValue, right: JsonValue, left_bytes: bytes, right_bytes: bytes,
) -> None:
    assert left == right  # Python's relation deliberately loses species here.
    assert canonical_json_bytes(left) == left_bytes
    assert canonical_json_bytes(right) == right_bytes
    assert semantic_hash(left) != semantic_hash(right)
