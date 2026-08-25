"""Shared exact-accounting seam for witnessed local projection adapters.

The public adapter registry is the one exception owner.  Ratchets consume
this module for *all* registry schema and identity validation; each gate keeps
its own scanner and policy.  A registry row's line is diagnostic evidence
only.  ``file/symbol/kind/fingerprint`` plus explicit ``multiplicity`` is the
complete identity/accounting shape.
"""

import ast
import hashlib
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
import json
from pathlib import Path
from typing import cast

_REGISTRY_RELATIVE_PATH = "tests/data/typed_carrier_boundary_approved_adapters.json"
REGISTRY_SCHEMA_ID = "lawvm.typed_carrier_boundary_approved_adapters"
REGISTRY_SCHEMA_VERSION = 3
DEBT_REGISTRY_SCHEMA_ID = "lawvm.typed_carrier_boundary_semantic_debt"
REGISTRY_IDENTITY_SPEC: dict[str, object] = {
    "fields": ["file", "symbol", "kind", "fingerprint"],
    "fingerprint": "sha256(ast-shape)[:16] for every observed hit",
    "multiplicity_field": "multiplicity",
    "line_role": "diagnostic_only",
}
_REGISTRY_ROW_FIELDS = frozenset(
    {
        "file",
        "symbol",
        "line",
        "kind",
        "fingerprint",
        "multiplicity",
        "category",
        "semantic_owner",
        "rationale",
        "witness_test",
        "deletion_trigger",
    }
)
_LOCAL_PROJECTION_CATEGORY = "local_projection_json"
_LOCAL_PROJECTION_FILE = "src/lawvm/core/projection_rows.py"
_LOCAL_PROJECTION_KIND = "bare_object"
_LOCAL_PROJECTION_ADAPTER_COUNT = 6


def stable_carrier_fingerprint(kind: str, role: str, node: ast.AST | None) -> str:
    """Hash a carrier's semantic AST shape without source locations."""

    assert node is not None
    shape = f"{kind}|{role}|{ast.dump(node, annotate_fields=True, include_attributes=False)}"
    return hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class ProjectionExceptionIdentity:
    """Stable identity for one witnessed annotation site, without line numbers."""

    file: str
    symbol: str
    kind: str
    fingerprint: str


def _registry_schema_id_for_path(path: Path) -> str:
    """Return the only schema ID admitted for a registry path."""

    if path.name == "typed_carrier_boundary_approved_adapters.json":
        return REGISTRY_SCHEMA_ID
    if path.name == "typed_carrier_boundary_semantic_debt.json":
        return DEBT_REGISTRY_SCHEMA_ID
    raise ValueError(f"unsupported typed-carrier registry path: {path}")


def _validate_registry_payload(
    payload: Mapping[str, object], *, expected_schema_id: str
) -> tuple[dict[str, object], ...]:
    """Validate and return registry rows under the exact shared schema.

    This is intentionally the sole parser for the approved/debt registry
    identity schema.  Callers may apply local category/cap policies after this
    boundary, but may not reinterpret schema, fingerprint, or multiplicity.
    """

    if payload.get("schema_id") != expected_schema_id:
        raise ValueError(
            f"typed-carrier registry schema_id must be {expected_schema_id!r}"
        )
    if payload.get("schema_version") != REGISTRY_SCHEMA_VERSION:
        raise ValueError(
            "typed-carrier registry schema_version must be "
            f"{REGISTRY_SCHEMA_VERSION}"
        )
    if payload.get("identity") != REGISTRY_IDENTITY_SPEC:
        raise ValueError("typed-carrier registry identity spec is not canonical")
    raw_max_rows = payload.get("max_rows")
    if (
        isinstance(raw_max_rows, bool)
        or not isinstance(raw_max_rows, int)
        or raw_max_rows < 0
    ):
        raise ValueError("typed-carrier registry max_rows must be a non-negative integer")
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list):
        raise ValueError("typed-carrier registry rows must be a list")
    rows: list[dict[str, object]] = []
    for raw_row in raw_rows:
        if not isinstance(raw_row, dict):
            raise ValueError("typed-carrier registry row must be an object")
        row = cast(dict[str, object], raw_row)
        if frozenset(row) != _REGISTRY_ROW_FIELDS:
            raise ValueError("typed-carrier registry row fields are not canonical")
        file_name = row.get("file")
        symbol = row.get("symbol")
        line = row.get("line")
        kind = row.get("kind")
        fingerprint = row.get("fingerprint")
        multiplicity = row.get("multiplicity")
        if not isinstance(file_name, str) or not file_name.startswith("src/lawvm/"):
            raise ValueError("typed-carrier registry row file must be a src/lawvm path")
        if not isinstance(symbol, str) or not symbol:
            raise ValueError("typed-carrier registry row symbol must be non-empty")
        if isinstance(line, bool) or not isinstance(line, int) or line <= 0:
            raise ValueError("typed-carrier registry row line must be positive")
        if not isinstance(kind, str) or not kind:
            raise ValueError("typed-carrier registry row kind must be non-empty")
        if (
            not isinstance(fingerprint, str)
            or len(fingerprint) != 16
            or any(char not in "0123456789abcdef" for char in fingerprint)
        ):
            raise ValueError(
                "typed-carrier registry row fingerprint must be lowercase sha256[:16]"
            )
        if isinstance(multiplicity, bool) or not isinstance(multiplicity, int) or multiplicity <= 0:
            raise ValueError("typed-carrier registry row multiplicity must be positive")
        for field in ("category", "semantic_owner", "rationale", "witness_test", "deletion_trigger"):
            value = row.get(field)
            if not isinstance(value, str) or not value:
                raise ValueError(f"typed-carrier registry row {field} must be non-empty")
        rows.append(row)
    if len(rows) > raw_max_rows:
        raise ValueError("typed-carrier registry rows exceed max_rows")
    return tuple(rows)


def load_registry_document(
    path: Path, *, expected_schema_id: str | None = None
) -> tuple[dict[str, object], tuple[dict[str, object], ...]]:
    """Load one registry document using the exact canonical schema."""

    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"typed-carrier registry root must be an object: {path}")
    schema_id = expected_schema_id or _registry_schema_id_for_path(path)
    rows = _validate_registry_payload(
        cast(Mapping[str, object], payload), expected_schema_id=schema_id
    )
    return cast(dict[str, object], payload), rows


def load_registry_rows(
    path: Path, *, expected_schema_id: str | None = None
) -> tuple[dict[str, object], ...]:
    """Load registry rows using the exact canonical schema."""

    _payload, rows = load_registry_document(path, expected_schema_id=expected_schema_id)
    return rows


def select_local_projection_identities(
    payload: Mapping[str, object],
) -> Counter[ProjectionExceptionIdentity]:
    """Select and validate the exact Core projection rows from registry data."""

    raw_rows = _validate_registry_payload(
        payload, expected_schema_id=REGISTRY_SCHEMA_ID
    )
    identities: Counter[ProjectionExceptionIdentity] = Counter()
    for raw_row in raw_rows:
        row = raw_row
        if row.get("category") != _LOCAL_PROJECTION_CATEGORY:
            continue
        if row.get("file") != _LOCAL_PROJECTION_FILE:
            raise ValueError("local projection registry row has the wrong file")
        if row.get("kind") != _LOCAL_PROJECTION_KIND:
            raise ValueError("local projection registry row has the wrong kind")
        file_name = row.get("file")
        symbol = row.get("symbol")
        kind = row.get("kind")
        fingerprint = row.get("fingerprint")
        assert isinstance(file_name, str)
        assert isinstance(symbol, str)
        assert isinstance(kind, str)
        assert isinstance(fingerprint, str)
        multiplicity = row.get("multiplicity")
        assert isinstance(multiplicity, int) and not isinstance(multiplicity, bool)
        assert multiplicity > 0
        identities[ProjectionExceptionIdentity(file_name, symbol, kind, fingerprint)] += multiplicity
    return identities


def load_local_projection_identities(
    repo_root: Path,
) -> Counter[ProjectionExceptionIdentity]:
    """Load the one normative registry and require its six witnessed rows."""

    rows = load_registry_rows(repo_root / _REGISTRY_RELATIVE_PATH)
    payload: dict[str, object] = {
        "schema_id": REGISTRY_SCHEMA_ID,
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "identity": REGISTRY_IDENTITY_SPEC,
        "max_rows": len(rows),
        "rows": list(rows),
    }
    identities = select_local_projection_identities(payload)
    assert sum(identities.values()) == _LOCAL_PROJECTION_ADAPTER_COUNT
    return identities


def count_unowned_projection_identities(
    observed: Collection[ProjectionExceptionIdentity] | Mapping[ProjectionExceptionIdentity, int],
    approved: Collection[ProjectionExceptionIdentity] | Mapping[ProjectionExceptionIdentity, int],
) -> int:
    """Count observed sites not covered by an exact registry identity."""

    def as_counter(
        value: Collection[ProjectionExceptionIdentity]
        | Mapping[ProjectionExceptionIdentity, int],
    ) -> Counter[ProjectionExceptionIdentity]:
        if isinstance(value, Mapping):
            counts: Counter[ProjectionExceptionIdentity] = Counter()
            typed_value = cast(Mapping[ProjectionExceptionIdentity, int], value)
            for identity, count in typed_value.items():
                counts[identity] = count
            return counts
        return Counter(value)

    observed_counts = as_counter(observed)
    approved_counts = as_counter(approved)
    return sum((observed_counts - approved_counts).values())
