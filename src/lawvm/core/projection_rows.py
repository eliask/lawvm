"""Strict normalization for mapping-row projection inputs.

Projection/report surfaces are accounting boundaries: malformed rows must
remain visible as a named boundary failure instead of being filtered out and
making an incomplete surface look complete.  This helper is deliberately
limited to JSON/projection plumbing; it does not interpret row semantics or
grant replay authority.
"""

from __future__ import annotations

from typing import Any, Mapping, cast


def require_mapping_rows(
    value: object,
    *,
    owner: str,
    field_name: str,
    allow_single_mapping: bool,
) -> tuple[Mapping[str, Any], ...]:
    """Return validated mapping rows, rejecting malformed projection input."""

    subject = f"{owner}.{field_name}"
    if value is None:
        return ()
    if allow_single_mapping and isinstance(value, Mapping):
        return (cast(Mapping[str, Any], value),)
    if not isinstance(value, (list, tuple)):
        if allow_single_mapping:
            raise TypeError(f"{subject} must be a mapping or list/tuple of mappings")
        raise TypeError(f"{subject} must be a list/tuple of mappings")
    rows: list[Mapping[str, Any]] = []
    for index, row in enumerate(value):
        if not isinstance(row, Mapping):
            raise TypeError(f"{subject}[{index}] must be a mapping")
        rows.append(cast(Mapping[str, Any], row))
    return tuple(rows)
