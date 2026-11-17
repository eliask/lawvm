"""``lawvm.canonical_json.v1`` — the substrate identity encoding.

Profile (OBJECT_MODEL_AND_PACK_V0.md §1.1; design §21.1):

    encoded = json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    canonical_json_bytes(obj) = escape_non_ascii_bmp(encoded).encode("utf-8")
    semantic_hash = "sha256:" + sha256(canonical_json_bytes(obj)).hexdigest()

This module owns the verified-on-disk trust-spine encoding. The certificate
and promotion-chain wrappers delegate to this owner; ``tests/substrate/
test_canonical_json.py`` pins their byte equality so the wrappers cannot drift.

NFC handling (§1.2): semantic-text string fields are normalized with
``unicodedata.normalize("NFC", s)`` **at object construction** — never at hash
time. The hasher is a pure byte function and does no normalization. Use
:func:`nfc` when building objects whose profile declares ``semantic_text``.

Strings and mapping keys must contain Unicode scalar values: surrogate code
points U+D800..U+DFFF are rejected before encoding.  Non-ASCII BMP scalars
retain the historical lowercase ``\\uXXXX`` spelling; astral scalars remain
literal UTF-8.  This makes the encoding injective over admitted Python strings
without changing preimages that contain no astral scalar.

The hash is **never** a member of the object it hashes (§1.3). Every semantic
object is transported as a two-field JSONL row ``{"object_hash": …,
"object": {…}}``; :func:`wrap_row` builds one and :func:`unwrap_and_verify`
recomputes and checks it (L0 integrity).
"""

import hashlib
import json
import unicodedata
from typing import Any, cast
from collections.abc import Mapping

from lawvm.core.regex_safety import compile_classifier_regex

# A JSON value admissible in a hashed object body. ``float`` is intentionally
# absent: §1.4 forbids float/NaN/Inf (dates are ISO-8601 strings). ``set`` is
# absent: emit a sorted array. ``dict`` is fine — ``sort_keys=True`` orders it.
JsonScalar = str | int | bool | None
# Static checker waist: ty collapses recursive JSON aliases into Divergent
# (astral-sh/ty#3699) and then fails thousands of call sites. Annotate the
# hashed-JSON value as Any for the type checker; ``_reject_non_canonical``
# remains the runtime recursive shape gate.
JsonValue = Any

class CanonicalJsonError(ValueError):
    """A value cannot be encoded under ``lawvm.canonical_json.v1`` (§1.4)."""


# One fixed class: surrogate admission is a scalar-value check.
_SURROGATE_CODE_POINT = compile_classifier_regex(
    r"[\uD800-\uDFFF]", classifier_id="canonical_json_surrogate_code_point"
)
_BMP_NON_ASCII_TRANSLATION: Mapping[int, str | int | None] | None = None


def _bmp_non_ascii_translation() -> Mapping[int, str | int | None]:
    """Historical lowercase ``\\uXXXX`` table for every non-ASCII BMP scalar.

    Astral scalars are absent, so :meth:`str.translate` leaves them as literal
    characters. The table is pure spelling data and is built once per process.
    """

    global _BMP_NON_ASCII_TRANSLATION
    table = _BMP_NON_ASCII_TRANSLATION
    if table is None:
        table = str.maketrans(
            {code_point: f"\\u{code_point:04x}" for code_point in range(0x80, 0x10000)}
        )
        _BMP_NON_ASCII_TRANSLATION = table
    return table


class _Violation(Exception):
    """Unwinding carrier for one §1.4 violation found by the located walk.

    The walk builds no path strings while it succeeds. A violation records the
    message pieces around its path (``head`` + path + ``leaf_suffix`` + ``tail``)
    and each enclosing container prepends its own label as the exception
    unwinds, so the formatted path exists only on failure.
    """

    def __init__(self, head: str, leaf_suffix: str, tail: str) -> None:
        super().__init__(head)
        self.head = head
        self.leaf_suffix = leaf_suffix
        self.tail = tail
        self.labels: list[str] = []

    def to_error(self) -> CanonicalJsonError:
        path = "<root>" + "".join(reversed(self.labels)) + self.leaf_suffix
        return CanonicalJsonError(f"{self.head}{path}{self.tail}")


def _string_violation(value: str, label: str) -> _Violation | None:
    """Return the surrogate violation of a non-ASCII string, else ``None``.

    ``label`` is the path component of the string itself relative to its
    container (``.<key>`` for a mapping key, the value's own label otherwise).
    """

    match = _SURROGATE_CODE_POINT.search(value)
    if match is None:
        return None
    index = match.start()
    code_point = ord(value[index])
    return _Violation(
        f"Unicode surrogate code point U+{code_point:04X} is forbidden at ",
        f"{label}[{index}]",
        "; canonical JSON admits Unicode scalar values only",
    )


def _escape_non_ascii_bmp(value: str) -> str:
    """Retain historical BMP escapes while leaving astral scalars literal."""

    if value.isascii():
        return value
    return value.translate(_bmp_non_ascii_translation())


def nfc(s: str) -> str:
    """NFC-normalize a semantic-text string (§1.2, normalize-at-construction).

    NFC **only**: NBSP, the section sign ``§`` and every legally-visible glyph
    are preserved. NBSP collapsing / display folding belong to
    ``display_text``/``search_text`` profiles, never to the hashed form.
    """
    return unicodedata.normalize("NFC", s)


_FLOAT_TAIL = "; §1.4 — dates are ISO strings, no floats"


def _float_violation(value: float) -> _Violation:
    return _Violation(
        "float is forbidden in a hashed object at ",
        "",
        f" (value {value!r}){_FLOAT_TAIL}",
    )


def _key_violation(key: object) -> _Violation:
    # Render the key's TYPE, never its value: an untrusted oversized `int` key would
    # raise a raw `ValueError` from its own `str()`/`repr()` (int-to-decimal limit)
    # before this typed error could be constructed.
    return _Violation(
        "non-string mapping key of type "
        f"{type(key).__name__} at ",
        "",
        "; §1.4 requires string keys",
    )


def _walk_non_canonical(obj: JsonValue) -> bool:
    """Walk ``obj`` and raise :class:`_Violation` for the first §1.4 violation.

    Returns True when the encoder must receive a copied tree (a read-only
    ``Mapping`` occurs). Leaves of the common exact builtin shapes are
    classified inline by their parent's loop, so only containers recurse and no
    path string is formatted unless a violation unwinds.
    """

    obj_type = type(obj)
    if obj_type is dict:
        needs_copy = False
        for key, value in obj.items():
            if type(key) is not str:
                if not isinstance(key, str):
                    raise _key_violation(key)
            if not key.isascii():
                violation = _string_violation(key, ".<key>")
                if violation is not None:
                    raise violation
            value_type = type(value)
            if value_type is str:
                if not value.isascii():
                    violation = _string_violation(value, f".{key}")
                    if violation is not None:
                        raise violation
            elif value is None or value_type is bool or value_type is int:
                pass
            else:
                try:
                    needs_copy = _walk_non_canonical(value) or needs_copy
                except _Violation as violation:
                    violation.labels.append(f".{key}")
                    raise
        return needs_copy
    if obj_type is list or obj_type is tuple:
        needs_copy = False
        for index, value in enumerate(obj):
            value_type = type(value)
            if value_type is str:
                if not value.isascii():
                    violation = _string_violation(value, f"[{index}]")
                    if violation is not None:
                        raise violation
            elif value is None or value_type is bool or value_type is int:
                pass
            else:
                try:
                    needs_copy = _walk_non_canonical(value) or needs_copy
                except _Violation as violation:
                    violation.labels.append(f"[{index}]")
                    raise
        return needs_copy
    if obj is None or obj_type is bool or obj_type is int:
        return False
    # Preserve the original broad acceptance surface for subclasses and
    # Mapping implementations.  These branches are cold on canonical IR
    # projections but remain necessary for the typed substrate contract.
    if isinstance(obj, str):
        violation = _string_violation(obj, "") if not obj.isascii() else None
        if violation is not None:
            raise violation
        return False
    if isinstance(obj, bool):
        return False
    if isinstance(obj, float):
        raise _float_violation(obj)
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise _key_violation(key)
            if not key.isascii():
                violation = _string_violation(key, ".<key>")
                if violation is not None:
                    raise violation
            try:
                _walk_non_canonical(value)
            except _Violation as violation:
                violation.labels.append(f".{key}")
                raise
        return True
    if isinstance(obj, (list, tuple)):
        needs_copy = False
        for index, value in enumerate(obj):
            try:
                needs_copy = _walk_non_canonical(value) or needs_copy
            except _Violation as violation:
                violation.labels.append(f"[{index}]")
                raise
        return needs_copy
    # set / frozenset / bytes / datetime / Decimal / arbitrary objects.
    raise _Violation(
        f"value of type {type(obj).__name__} is not canonical-JSON at ",
        "",
        "; §1.4",
    )


# Type tests below compare ``id(type)`` of the exact builtin types.  Set
# membership of the type objects themselves would go through the metaclass's
# ``__hash__``/``__eq__``, which a subclass can make equal to ``str``/``int``.
_STR_TYPE_IDS = frozenset({id(str)})
_JSON_SCALAR_TYPE_IDS = frozenset({id(str), id(int), id(bool), id(type(None))})
_JSON_NODE_TYPE_IDS = _JSON_SCALAR_TYPE_IDS | {id(dict), id(list)}


def _is_exact_json_container(node: Any) -> bool:
    """``node`` is an exact ``dict`` or ``list``; see :func:`is_exact_json_tree`.

    ``Any`` is local to this private predicate: it receives only values whose
    exact type the caller just tested and never leaves this module.
    """

    if type(node) is dict:
        if not set(map(id, map(type, node))) <= _STR_TYPE_IDS:
            return False
        children = node.values()
    else:
        children = node
    child_type_ids = set(map(id, map(type, children)))
    if child_type_ids <= _JSON_SCALAR_TYPE_IDS:
        return True
    if not child_type_ids <= _JSON_NODE_TYPE_IDS:
        return False
    for child in children:
        child_type = type(child)
        if (child_type is dict or child_type is list) and not _is_exact_json_container(child):
            return False
    return True


def is_exact_json_tree(obj: object) -> bool:
    """True when ``obj`` is a dict/list tree of exact ``str``/``int``/``bool``/``None``
    leaves with exact-``str`` dict keys, and nothing else.

    Strings are not inspected: a string may still hold a surrogate code point,
    which the canonical encoder checks separately. Leaf types are tested in C
    (``map``/``set``) once per container, so a leaf costs no Python-level
    visit. This is a closed-shape predicate only; it builds no diagnostic.
    """

    obj_type = type(obj)
    return (obj_type is dict or obj_type is list) and _is_exact_json_container(obj)


def _reject_non_canonical(obj: JsonValue) -> bool:
    """Fail loudly on any value §1.4 forbids in a hashed object.

    Return True when the encoder must receive a copied tree. ``json.dumps``
    accepts exact ``dict``, ``list``, and ``tuple`` containers, and it rejects
    read-only mappings such as ``FrozenDict``. The copy is required only when
    such a mapping occurs. Validation still walks the whole value either way.
    """

    try:
        return _walk_non_canonical(obj)
    except _Violation as violation:
        raise violation.to_error() from None


def _json_encoder_value(value: JsonValue) -> JsonValue:
    """Materialize accepted Mapping carriers for the stdlib encoder.

    ``json.dumps`` knows about concrete ``dict``/``list`` containers but
    not read-only ``Mapping`` carriers such as core ``FrozenDict``.  The
    validation walk already owns the recursive grammar; this projection
    only converts that validated shape to the encoder's concrete JSON
    containers and does not infer or discard semantic values. Exact
    ``dict`` and ``list`` values take the type fast path so the common
    projection does not pay an abstract mapping check.
    """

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


def _encoder_rejection(obj: JsonValue, exact: bool, exc: ValueError) -> CanonicalJsonError:
    """Typed error for a ``json.dumps`` failure after the forbidden-type guard.

    The only remaining encoder failure is an integer whose decimal rendering
    exceeds ``sys.get_int_max_str_digits()`` — a normally constructible but
    non-representable value. An exact tree skipped the located walk, so a
    surrogate violation (which that walk reports first) is looked for before
    the encoder failure is reported.
    """

    if exact:
        _reject_non_canonical(obj)
    return CanonicalJsonError(f"value is not canonical-JSON (encoder rejected it): {exc}")


def canonical_json_bytes(obj: JsonValue) -> bytes:
    """UTF-8 bytes of the ``lawvm.canonical_json.v1`` encoding (§1.1).

    Byte-for-byte identical to ``certificate_bundle.canonical_json_bytes``.
    The forbidden-type guard runs first so a ``float``/``set``/``bytes`` never
    silently reaches ``json.dumps`` (which would either accept a float or raise
    a generic ``TypeError`` without a substrate-named diagnostic).

    An exact builtin tree is admitted by :func:`is_exact_json_tree` without a
    Python-level visit per leaf; its only remaining failure is a surrogate code
    point, found below in the literal encoding and named by the located walk.
    Every other shape takes the located walk directly.
    """
    exact = is_exact_json_tree(obj)
    needs_copy = False if exact else _reject_non_canonical(obj)
    try:
        encoded = json.dumps(
            _json_encoder_value(obj) if needs_copy else obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except ValueError as exc:
        raise _encoder_rejection(obj, exact, exc) from exc
    if exact and not encoded.isascii() and _SURROGATE_CODE_POINT.search(encoded) is not None:
        _reject_non_canonical(obj)
    return _escape_non_ascii_bmp(encoded).encode("utf-8")


def semantic_hash(obj: JsonValue) -> str:
    """``"sha256:" + sha256(canonical_json_bytes(obj)).hexdigest()`` (§1.1)."""
    return "sha256:" + hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def wrap_row(obj: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Build a ``{"object_hash": …, "object": …}`` JSONL row (§1.3).

    ``object_hash`` is ``semantic_hash`` over the object body alone — i.e.
    ``leaf_hash`` *without* a domain tag (root membership applies the domain
    tag separately, §2). The hash is never a member of ``object``.
    """
    body: dict[str, JsonValue] = {key: value for key, value in obj.items()}
    return {"object_hash": semantic_hash(body), "object": body}


def unwrap_and_verify(row: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Recompute the row hash and return ``object`` iff it matches (§1.3).

    L0 integrity: the reader recomputes ``semantic_hash(row["object"])`` and
    rejects the row if it differs from ``row["object_hash"]``.
    """
    if "object_hash" not in row or "object" not in row:
        raise CanonicalJsonError("row is not a {object_hash, object} wrapper (§1.3)")
    declared = row["object_hash"]
    body = row["object"]
    if not isinstance(declared, str):
        raise CanonicalJsonError("object_hash must be a string (§1.3)")
    if not isinstance(body, Mapping):
        raise CanonicalJsonError("object must be a JSON object (§1.3)")
    typed_body = cast(Mapping[str, JsonValue], body)
    recomputed = semantic_hash(typed_body)
    if recomputed != declared:
        raise CanonicalJsonError(
            f"object_hash mismatch (tamper/corruption): declared {declared}, "
            f"recomputed {recomputed} (§1.3 L0 integrity)"
        )
    result: dict[str, JsonValue] = {key: value for key, value in typed_body.items()}
    return result
