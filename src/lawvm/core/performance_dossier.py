"""Complete typed parity dossier for performance experiments.

Performance work must compare the whole governed product, not only rendered
text, a value root, or a benchmark score.  ``PerformanceDossier`` is a detached
observation carrier: each named plane/receipt stream is supplied as canonical
bytes by its owning producer, and the comparator reports every differing part.
It carries no replay authority and cannot be used as a mutation permit.
"""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from collections.abc import Iterable, Mapping

from lawvm.substrate.canonical_json import JsonValue

DOSSIER_SCHEMA = "lawvm.performance_dossier.v1"
OrderSemantics = Literal["ordered", "multiset"]


class DossierPartName(StrEnum):
    """The complete set of parity subjects required by the programme."""

    VALUE = "value"
    EVIDENCE = "evidence"
    RESIDUALS = "residuals"
    FINDINGS = "findings"
    COVERAGE = "coverage"
    AUTHORITY = "authority"
    ACCEPTED_OPERATIONS = "accepted_operations"
    REJECTED_OPERATIONS = "rejected_operations"
    PENDING_OPERATIONS = "pending_operations"
    RECEIPTS = "receipts"
    WRITE_AUDITS = "write_audits"
    TEMPORAL_EVENTS = "temporal_events"
    MIGRATION_EVENTS = "migration_events"
    STATE_ROOTS = "state_roots"
    MATERIALISATIONS = "materialisations"
    SOURCE_ANCHORS = "source_anchors"
    FAILURE_DISPOSITION = "failure_disposition"


_PART_ORDER = tuple(DossierPartName)


def _canonical_json(value: JsonValue) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_json_bytes(value: JsonValue) -> bytes:
    """Encode a JSON-boundary projection canonically for one dossier part."""

    return _canonical_json(value)


def canonical_multiset_json_bytes(values: Iterable[JsonValue]) -> bytes:
    """Encode an order-independent JSON row collection as sorted bytes.

    The owning phase decides whether a stream is order-bearing.  This helper is
    only for explicitly non-semantic collections; it never silently changes an
    ordered event stream.
    """

    encoded = sorted(_canonical_json(value) for value in values)
    return _canonical_json([item.decode("utf-8") for item in encoded])


def _required_text(name: str, value: JsonValue) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    return value


def _reject_duplicate_keys(pairs: list[tuple[str, JsonValue]]) -> Mapping[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DossierPart:
    """One complete canonical subject in the parity dossier."""

    name: DossierPartName
    payload: bytes
    order_semantics: OrderSemantics

    def __post_init__(self) -> None:
        if not isinstance(self.name, DossierPartName):
            raise TypeError("DossierPart.name must be DossierPartName")
        if type(self.payload) is not bytes:
            raise TypeError("DossierPart.payload must be bytes")
        if self.order_semantics not in {"ordered", "multiset"}:
            raise ValueError("DossierPart.order_semantics must be ordered or multiset")

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.payload).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PerformanceDossier:
    """Complete detached output account for one exact workload."""

    subject_id: str
    semantic_input_root: str
    parts: tuple[DossierPart, ...]
    schema: str = DOSSIER_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != DOSSIER_SCHEMA:
            raise ValueError(f"unsupported performance dossier schema: {self.schema!r}")
        object.__setattr__(self, "subject_id", _required_text("subject_id", self.subject_id))
        object.__setattr__(
            self,
            "semantic_input_root",
            _required_text("semantic_input_root", self.semantic_input_root),
        )
        parts = tuple(self.parts)
        if len(parts) != len(_PART_ORDER) or any(
            not isinstance(part, DossierPart) for part in parts
        ):
            raise TypeError(
                "PerformanceDossier.parts must contain exactly one typed row per dossier part"
            )
        if tuple(part.name for part in parts) != _PART_ORDER:
            raise ValueError(
                "PerformanceDossier.parts must be in canonical DossierPartName order"
            )
        if len({part.name for part in parts}) != len(parts):
            raise ValueError("PerformanceDossier.parts contains duplicate names")
        object.__setattr__(self, "parts", parts)

    @classmethod
    def from_mapping(
        cls,
        *,
        subject_id: str,
        semantic_input_root: str,
        payloads: Mapping[DossierPartName, tuple[bytes, OrderSemantics]],
    ) -> PerformanceDossier:
        """Build the complete carrier while rejecting missing/extra subjects."""

        if set(payloads) != set(_PART_ORDER):
            raise ValueError("dossier payload mapping must cover every named part exactly")
        return cls(
            subject_id=subject_id,
            semantic_input_root=semantic_input_root,
            parts=tuple(
                DossierPart(name=name, payload=payloads[name][0], order_semantics=payloads[name][1])
                for name in _PART_ORDER
            ),
        )

    def to_wire(self) -> Mapping[str, JsonValue]:
        return {
            "schema": self.schema,
            "subject_id": self.subject_id,
            "semantic_input_root": self.semantic_input_root,
            "parts": [
                {
                    "name": part.name.value,
                    "payload_hex": part.payload.hex(),
                    "order_semantics": part.order_semantics,
                }
                for part in self.parts
            ],
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "PerformanceDossier":  # pep649-forward-ref: runtime-name / icontract
        if type(raw) is not bytes:
            raise TypeError("PerformanceDossier.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("performance dossier is not valid UTF-8 JSON") from exc
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema",
            "subject_id",
            "semantic_input_root",
            "parts",
        }:
            raise ValueError("performance dossier fields do not match schema")
        rows = decoded["parts"]
        if not isinstance(rows, list) or len(rows) != len(_PART_ORDER):
            raise ValueError("performance dossier parts are incomplete")
        parts: list[DossierPart] = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {
                "name",
                "payload_hex",
                "order_semantics",
            }:
                raise ValueError("performance dossier part row is malformed")
            try:
                name = DossierPartName(row["name"])
                payload = bytes.fromhex(row["payload_hex"])
            except (TypeError, ValueError) as exc:
                raise ValueError("performance dossier part row is invalid") from exc
            order_semantics = row["order_semantics"]
            if order_semantics not in {"ordered", "multiset"}:
                raise ValueError("performance dossier part order semantics are invalid")
            parts.append(DossierPart(name=name, payload=payload, order_semantics=order_semantics))
        try:
            dossier = cls(
                subject_id=_required_text("subject_id", decoded["subject_id"]),
                semantic_input_root=_required_text(
                    "semantic_input_root", decoded["semantic_input_root"]
                ),
                parts=tuple(parts),
                schema=_required_text("schema", decoded["schema"]),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"performance dossier contains invalid fields: {exc}"
            ) from exc
        if dossier.canonical_bytes() != raw:
            raise ValueError("performance dossier is not canonically encoded")
        return dossier


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DossierMismatch:
    """One bounded, typed difference between two complete dossiers."""

    field: str
    expected: str
    actual: str

    def __post_init__(self) -> None:
        _required_text("DossierMismatch.field", self.field)
        _required_text("DossierMismatch.expected", self.expected)
        _required_text("DossierMismatch.actual", self.actual)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DossierComparison:
    """All differences, never only the first mismatch."""

    equivalent: bool
    mismatches: tuple[DossierMismatch, ...] = ()

    def __post_init__(self) -> None:
        mismatches = tuple(self.mismatches)
        if not all(isinstance(item, DossierMismatch) for item in mismatches):
            raise TypeError("DossierComparison.mismatches must contain typed rows")
        if self.equivalent and mismatches:
            raise ValueError("equivalent dossier comparison cannot carry mismatches")
        if not self.equivalent and not mismatches:
            raise ValueError("non-equivalent dossier comparison needs mismatches")
        object.__setattr__(self, "mismatches", mismatches)


def _digest_or_identity(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}/len:{len(value)}"


def compare_performance_dossiers(
    expected: PerformanceDossier,
    actual: PerformanceDossier,
) -> DossierComparison:
    """Compare all planes, partitions, receipts, events, and failure rows."""

    if not isinstance(expected, PerformanceDossier) or not isinstance(
        actual, PerformanceDossier
    ):
        raise TypeError("compare_performance_dossiers expects PerformanceDossier values")
    mismatches: list[DossierMismatch] = []
    if expected.subject_id != actual.subject_id:
        mismatches.append(DossierMismatch(field="subject_id", expected=expected.subject_id, actual=actual.subject_id))
    if expected.semantic_input_root != actual.semantic_input_root:
        mismatches.append(
            DossierMismatch(
                field="semantic_input_root",
                expected=expected.semantic_input_root,
                actual=actual.semantic_input_root,
            )
        )
    for expected_part, actual_part in zip(expected.parts, actual.parts, strict=True):
        if expected_part.order_semantics != actual_part.order_semantics:
            mismatches.append(
                DossierMismatch(
                    field=f"{expected_part.name.value}.order_semantics",
                    expected=expected_part.order_semantics,
                    actual=actual_part.order_semantics,
                )
            )
        if expected_part.payload != actual_part.payload:
            mismatches.append(
                DossierMismatch(
                    field=expected_part.name.value,
                    expected=_digest_or_identity(expected_part.payload),
                    actual=_digest_or_identity(actual_part.payload),
                )
            )
    return DossierComparison(equivalent=not mismatches, mismatches=tuple(mismatches))


__all__ = [
    "DOSSIER_SCHEMA",
    "DossierComparison",
    "DossierMismatch",
    "DossierPart",
    "DossierPartName",
    "PerformanceDossier",
    "canonical_json_bytes",
    "canonical_multiset_json_bytes",
    "compare_performance_dossiers",
]
