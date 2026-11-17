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
from collections.abc import Mapping, Sequence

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


def _require_scalar_string(value: str, *, path: str) -> None:
    """Reject Python strings containing a Unicode surrogate code point."""

    # ASCII strings cannot contain U+D800..U+DFFF. ``str.isascii`` reads the
    # compact-string kind and does not walk the characters.
    if value.isascii():
        return
    match = _SURROGATE_CODE_POINT.search(value)
    if match is None:
        return
    index = match.start()
    code_point = ord(value[index])
    raise CanonicalJsonError(
        "Unicode surrogate code point "
        f"U+{code_point:04X} is forbidden at {path}[{index}]; "
        "canonical JSON admits Unicode scalar values only"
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


def _reject_non_canonical(obj: object, path: str = "<root>") -> bool:
    """Fail loudly on any value §1.4 forbids in a hashed object.

    Return True when the encoder must receive a copied tree. ``json.dumps``
    accepts exact ``dict``, ``list``, and ``tuple`` containers, and it rejects
    read-only mappings such as ``FrozenDict``. The copy is required only when
    such a mapping occurs. Validation still walks the whole value either way.

    ``bool`` is checked before ``int`` because ``isinstance(True, int)`` is
    True in Python; both are allowed, but the order keeps the float guard
    (``isinstance`` of ``int`` excludes ``bool`` already) unambiguous.
    """
    # Canonical projections overwhelmingly contain exact builtin JSON values.
    # Dispatch those without invoking ``typing``/ABC ``__instancecheck__``;
    # the broad isinstance fallbacks below preserve the original contract for
    # subclasses and third-party mappings.
    obj_type = type(obj)
    if obj_type is str:
        _require_scalar_string(cast(str, obj), path=path)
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
                # Render the key's TYPE, never its value: an untrusted oversized `int` key would
                # raise a raw `ValueError` from its own `str()`/`repr()` (int-to-decimal limit)
                # before this typed error could be constructed.
                raise CanonicalJsonError(
                    f"non-string mapping key of type {type(key).__name__} at {path}; "
                    "§1.4 requires string keys"
                )
            _require_scalar_string(key, path=f"{path}.<key>")
            needs_copy = _reject_non_canonical(value, f"{path}.{key}") or needs_copy
        return needs_copy
    if obj_type is list or obj_type is tuple:
        needs_copy = False
        for index, value in enumerate(cast(Sequence[object], obj)):
            needs_copy = _reject_non_canonical(value, f"{path}[{index}]") or needs_copy
        return needs_copy
    # Preserve the original broad acceptance surface for subclasses and
    # Mapping implementations.  These branches are cold on canonical IR
    # projections but remain necessary for the typed substrate contract.
    if isinstance(obj, str):
        _require_scalar_string(obj, path=path)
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
                # Render the key's TYPE, never its value: an untrusted oversized `int` key would
                # raise a raw `ValueError` from its own `str()`/`repr()` (int-to-decimal limit)
                # before this typed error could be constructed.
                raise CanonicalJsonError(
                    f"non-string mapping key of type {type(key).__name__} at {path}; "
                    "§1.4 requires string keys"
                )
            _require_scalar_string(key, path=f"{path}.<key>")
            _reject_non_canonical(value, f"{path}.{key}")
        return True
    if isinstance(obj, (list, tuple)):
        needs_copy = False
        for index, value in enumerate(obj):
            needs_copy = _reject_non_canonical(value, f"{path}[{index}]") or needs_copy
        return needs_copy
    # set / frozenset / bytes / datetime / Decimal / arbitrary objects.
    raise CanonicalJsonError(
        f"value of type {type(obj).__name__} is not canonical-JSON at {path}; §1.4"
    )


# Identity-based type IDs cannot invoke a subclass metaclass's __hash__/__eq__.
_STR_TYPE_IDS = frozenset({id(str)})
_JSON_SCALAR_TYPE_IDS = frozenset({id(str), id(int), id(bool), id(type(None))})
_JSON_NODE_TYPE_IDS = _JSON_SCALAR_TYPE_IDS | {id(dict), id(list)}


def is_exact_json_tree(obj: object) -> bool:
    """Conservatively recognize exact dict/list trees without executing user code.

    Per-container map/set scans classify leaves in C. Strings may contain
    surrogates; the encoder checks those separately. Repeated containers with
    container children take the located walk, preserving recursive cycle errors.
    """

    if type(obj) is not dict and type(obj) is not list:
        return False
    pending = [obj]
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        if type(node) is dict:
            if not set(map(id, map(type, node))) <= _STR_TYPE_IDS:
                return False
            children = node.values()
        else:
            children = node
        child_type_ids = set(map(id, map(type, children)))
        if child_type_ids <= _JSON_SCALAR_TYPE_IDS:
            continue
        if not child_type_ids <= _JSON_NODE_TYPE_IDS:
            return False
        node_id = id(node)
        if node_id in seen:
            return False
        seen.add(node_id)
        for child in children:
            if type(child) is dict or type(child) is list:
                pending.append(child)
    return True


def _canonical_json_bytes_after_exact_tree(obj: JsonValue) -> bytes:
    """Encode one tree immediately after exact-tree admission.

    This private continuation has no reusable validation status: callers must
    perform the exact-tree admission in the same computation.  It keeps the
    encoder, surrogate check, and typed encoder-failure path owned by this
    module while avoiding a second shape scan at the qualified identity
    boundary.
    """
    try:
        encoded = json.dumps(
            obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (ValueError, RecursionError) as exc:
        # An exact tree can still contain an oversized integer or exceed the
        # encoder's recursion budget.  Preserve the public diagnostic path.
        _reject_non_canonical(obj)
        if isinstance(exc, RecursionError):
            raise
        raise CanonicalJsonError(
            f"value is not canonical-JSON (encoder rejected it): {exc}"
        ) from exc
    if not encoded.isascii() and _SURROGATE_CODE_POINT.search(encoded) is not None:
        # Exact-tree admission checks species, not scalar contents.  Keep the
        # canonical path and code-point diagnostic for surrogate strings.
        _reject_non_canonical(obj)
    return _escape_non_ascii_bmp(encoded).encode("utf-8")


def canonical_json_bytes(obj: JsonValue) -> bytes:
    """UTF-8 bytes of the ``lawvm.canonical_json.v1`` encoding (§1.1).

    Byte-for-byte identical to ``certificate_bundle.canonical_json_bytes``.
    The forbidden-type guard runs first so a ``float``/``set``/``bytes`` never
    silently reaches ``json.dumps`` (which would either accept a float or raise
    a generic ``TypeError`` without a substrate-named diagnostic).

    Exact builtin trees skip the located walk; surrogate and encoder failures
    use that walk for diagnostics. Polymorphic inputs retain eager path
    formatting because formatting hooks can affect admission and bytes.
    """
    try:
        exact = is_exact_json_tree(obj)
    except RecursionError:
        # Preserve the located walk's frame budget at deep ambient call sites.
        exact = False
    needs_copy = False if exact else _reject_non_canonical(obj)

    def _json_encoder_value(value: JsonValue) -> JsonValue:
        """Materialize accepted Mapping carriers for the stdlib encoder.

        ``json.dumps`` knows about concrete ``dict``/``list`` containers but
        not read-only ``Mapping`` carriers such as core ``FrozenDict``.  The
        validation above already owns the recursive grammar; this projection
        only converts that validated shape to the encoder's concrete JSON
        containers and does not infer or discard semantic values. Exact
        ``dict`` and ``list`` values take the type fast path so the common
        projection does not pay an abstract mapping check.
        """

        value_type = type(value)
        if value_type is dict:
            return {
                key: _json_encoder_value(inner)
                for key, inner in cast(dict[object, object], value).items()
            }
        if value_type is list or value_type is tuple:
            return [_json_encoder_value(inner) for inner in cast(Sequence[object], value)]
        if value_type is str or value is None or value_type is bool or value_type is int:
            return value
        if isinstance(value, Mapping):
            return {
                key: _json_encoder_value(inner)
                for key, inner in value.items()
            }
        return value

    try:
        encoded = json.dumps(
            _json_encoder_value(obj) if needs_copy else obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (ValueError, RecursionError) as exc:
        # The located walk must run in this frame: an extra wrapper can turn a
        # typed diagnostic near the recursion limit into RecursionError.
        if exact:
            _reject_non_canonical(obj)
        if isinstance(exc, RecursionError):
            raise
        raise CanonicalJsonError(f"value is not canonical-JSON (encoder rejected it): {exc}") from exc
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
