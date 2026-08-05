"""Typed scalar decoders shared by UK manual-claim deserializers."""

from __future__ import annotations

from collections.abc import Mapping


def uk_claim_string_field(
    row: Mapping[str, object],
    field_name: str,
    *,
    default: str = "",
) -> str:
    """Decode one authored scalar without turning malformed input into text.

    Missing fields retain the claim family's validator-facing default.  A
    present non-string value is a malformed persisted carrier and must remain in
    the manual store residual lane instead of becoming an identifier, source
    witness, or resolution through ``str(...)`` coercion.
    """

    if field_name not in row:
        return default
    value = row[field_name]
    if not isinstance(value, str):
        raise ValueError(
            f"manual claim field {field_name!r} must be a string; "
            f"got {type(value).__name__}"
        )
    return value
