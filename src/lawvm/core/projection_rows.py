"""Strict normalization for mapping-row projection inputs.

Projection/report surfaces are accounting boundaries: malformed rows must
remain visible as a named boundary failure instead of being filtered out and
making an incomplete surface look complete.  This helper is deliberately
limited to JSON/projection plumbing; it does not interpret row semantics or
grant replay authority.
"""

from collections.abc import Mapping, Sequence

from lawvm.substrate.canonical_json import JsonValue


# Stable diagnostic for mapping rows crossing the projection boundary.  Row
# values remain opaque to this helper, but field names are semantic keys and
# must not be silently coerced from arbitrary Python objects.
PROJECTION_ROW_SHAPE_RULE_ID = "projection_rows.row_shape"
PROJECTION_ROW_STRING_SEQUENCE_RULE_ID = "projection_rows.string_sequence"
PROJECTION_ROW_STRING_TUPLE_RULE_ID = "projection_rows.string_tuple"

def _validated_string_tuple(
    value: tuple[JsonValue, ...], *, subject: str
) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{subject} must be a tuple of strings")
    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(f"{subject}[{index}] must be a string")
        result.append(item)
    return tuple(result)


def _validated_string_key_mapping(
    value: Mapping[JsonValue, JsonValue],
    *,
    subject: str,
    rule_id: str,
) -> Mapping[str, JsonValue]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{subject} must be a mapping; rule_id={rule_id}")
    result: dict[str, JsonValue] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise TypeError(f"{subject} keys must be strings; rule_id={rule_id}")
        result[key] = item
    return result


def require_string_tuple(
    value: object,
    *,
    subject: str,
    rule_id: str = PROJECTION_ROW_STRING_TUPLE_RULE_ID,
) -> tuple[str, ...]:
    """Validate an exact native tuple of non-blank string identifiers.

    Mapping/projection inputs use :func:`require_string_sequence`; native
    frozen carriers use this stricter waist so a mutable list or blank entry
    cannot cross the boundary as an apparently valid identifier sequence.
    Values are preserved verbatim (including intentional surrounding text);
    this helper only owns container and element shape.

    This is an explicit, witnessed local projection exception: callers may
    supply a nullable JSON/mapping read, but runtime rejects non-tuples before
    a typed projection value crosses the boundary.
    """

    if not isinstance(value, tuple) or isinstance(value, str):
        raise TypeError(
            f"{subject} must be a tuple of strings; rule_id={rule_id}"
        )
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(
                f"{subject} must contain strings; invalid index={index}; "
                f"rule_id={rule_id}"
            )
        if not item.strip():
            raise ValueError(
                f"{subject}[{index}] must be non-blank; rule_id={rule_id}"
            )
    return _validated_string_tuple(value, subject=f"{subject}; rule_id={rule_id}")


def require_mapping_string(
    value: object,
    *,
    owner: str,
    field_name: str,
    required: bool,
) -> str:
    """Validate a scalar string in a legacy projection mapping.

    ``None`` is the explicit absent-value representation for optional fields.
    Required fields retain their carrier-level empty-value diagnostic instead
    of being stringified into a plausible value.
    """

    subject = f"{owner}.{field_name}"
    if value is None:
        if required:
            raise ValueError(f"{subject} is required")
        return ""
    if not isinstance(value, str):
        raise TypeError(f"{subject} must be a string")
    text = value.strip() if required else value
    if required and not text:
        raise ValueError(f"{subject} is required")
    return text


def require_string_key_mapping(
    value: object,
    *,
    owner: str,
    field_name: str,
    rule_id: str,
) -> Mapping[str, JsonValue]:
    """Validate a mapping whose keys cross a typed projection boundary.

    Mapping values remain opaque evidence; only the key type is owned here.
    Callers must represent an omitted optional field as ``{}`` before calling
    this helper.  An explicit ``None`` or another malformed value therefore
    remains rejectable instead of being silently treated as absent.

    This is an explicit, witnessed local projection exception: callers may
    supply a nullable JSON/mapping read, but runtime rejects non-mappings
    before a typed projection value crosses the boundary.
    """

    subject = f"{owner}.{field_name}"
    if not isinstance(value, Mapping):
        raise TypeError(f"{subject} must be a mapping; rule_id={rule_id}")
    return _validated_string_key_mapping(
        value,
        subject=subject,
        rule_id=rule_id,
    )


def require_mapping_rows(
    value: object,
    *,
    owner: str,
    field_name: str,
    allow_single_mapping: bool,
    mapping_key_rule_id: str = PROJECTION_ROW_SHAPE_RULE_ID,
) -> tuple[Mapping[str, JsonValue], ...]:
    """Return validated mapping rows, rejecting malformed projection input."""

    subject = f"{owner}.{field_name}"
    if value is None:
        return ()
    if allow_single_mapping and isinstance(value, Mapping):
        return (
            _require_row_mapping(
                value,
                subject=subject,
                rule_id=mapping_key_rule_id,
            ),
        )
    if not isinstance(value, (list, tuple)):
        if allow_single_mapping:
            raise TypeError(f"{subject} must be a mapping or list/tuple of mappings")
        raise TypeError(f"{subject} must be a list/tuple of mappings")
    rows: list[Mapping[str, JsonValue]] = []
    for index, row in enumerate(value):
        if not isinstance(row, Mapping):
            raise TypeError(f"{subject}[{index}] must be a mapping")
        rows.append(
            _require_row_mapping(
                row,
                subject=f"{subject}[{index}]",
                rule_id=mapping_key_rule_id,
            )
        )
    return tuple(rows)


def require_typed_rows[RowT](
    value: object,
    *,
    owner: str,
    field_name: str,
    row_types: tuple[type[RowT], ...],
    row_description: str,
    mapping_key_rule_id: str = PROJECTION_ROW_SHAPE_RULE_ID,
) -> tuple[RowT | Mapping[str, JsonValue], ...]:
    """Validate a typed-carrier or mapping row collection.

    Projection adapters may accept either a native carrier or a legacy mapping,
    but a present collection must retain that row shape.  This helper keeps the
    boundary check shared while leaving carrier interpretation to each adapter.
    """

    subject = f"{owner}.{field_name}"

    if isinstance(value, row_types) or isinstance(value, Mapping):
        if isinstance(value, Mapping):
            return (
                _require_row_mapping(
                    value,
                    subject=subject,
                    rule_id=mapping_key_rule_id,
                ),
            )
        return (value,)
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise TypeError(
            f"{subject} must be a {row_description}, mapping, "
            f"or list/tuple of {row_description}s"
        )
    rows: list[RowT | Mapping[str, JsonValue]] = []
    for index, row in enumerate(value):
        if not isinstance(row, row_types) and not isinstance(row, Mapping):
            raise TypeError(
                f"{subject}[{index}] must be a {row_description} or mapping"
            )
        if isinstance(row, Mapping):
            rows.append(
                _require_row_mapping(
                    row,
                    subject=f"{subject}[{index}]",
                    rule_id=mapping_key_rule_id,
                )
            )
        else:
            rows.append(row)
    return tuple(rows)


def _require_row_mapping(
    value: Mapping[JsonValue, JsonValue],
    *,
    subject: str,
    rule_id: str,
) -> Mapping[str, JsonValue]:
    """Validate mapping keys before exposing a row as a typed projection row."""

    if not isinstance(value, Mapping):
        raise TypeError(f"{subject} must be a mapping")
    return _validated_string_key_mapping(
        value,
        subject=subject,
        rule_id=rule_id,
    )


def require_typed_sequence[RowT](
    value: object,
    *,
    owner: str,
    field_name: str,
    row_type: type[RowT],
    row_description: str,
) -> tuple[RowT, ...]:
    """Validate a collection that admits only one native carrier type."""

    subject = f"{owner}.{field_name}"
    if isinstance(value, row_type):
        return (value,)
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise TypeError(
            f"{subject} must be a {row_description} or list/tuple of {row_description}s"
        )
    rows: list[RowT] = []
    for index, row in enumerate(value):
        if not isinstance(row, row_type):
            raise TypeError(f"{subject}[{index}] must be a {row_description}")
        rows.append(row)
    return tuple(rows)


def require_string_sequence(
    value: Sequence[str] | None,
    *,
    owner: str,
    field_name: str,
    allow_none: bool = True,
) -> tuple[str, ...]:
    """Return a validated string sequence from a projection/transport field.

    ``None`` is the explicit absent-value representation used by optional
    projection fields.  Set ``allow_none=False`` for native typed carriers
    whose declared tuple field has no ``None`` representation. Once a field is
    present, its container and every row must retain their typed shape;
    stringification would turn malformed evidence into a plausible-looking tag
    and silently erase the failure.  Empty or whitespace-only entries are
    present malformed values, not an alternate spelling of absence.
    """

    subject = f"{owner}.{field_name}"
    if value is None:
        if not allow_none:
            raise TypeError(
                f"{subject} must be a list/tuple of strings; "
                f"rule_id={PROJECTION_ROW_STRING_SEQUENCE_RULE_ID}"
            )
        return ()
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise TypeError(
            f"{subject} must be a list/tuple of strings; "
            f"rule_id={PROJECTION_ROW_STRING_SEQUENCE_RULE_ID}"
        )
    normalized: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(
                f"{subject}[{index}] must be a string; "
                f"rule_id={PROJECTION_ROW_STRING_SEQUENCE_RULE_ID}"
            )
        text = item.strip()
        if not text:
            raise ValueError(
                f"{subject}[{index}] must be a non-empty string; "
                f"rule_id={PROJECTION_ROW_STRING_SEQUENCE_RULE_ID}"
            )
        normalized.append(text)
    return tuple(normalized)
