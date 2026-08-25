"""Shared source/digest witness projection contracts."""

import hashlib
from lawvm.substrate.canonical_json import JsonValue
from dataclasses import dataclass, field
from collections.abc import Iterable as IterableABC
from typing import final
from collections.abc import Iterable, Mapping, Sequence

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, require_frozen_diagnostic_mapping
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_key_mapping,
)

_SOURCE_WITNESS_REPORT_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "source_witness_as_replay_authorization",
    "digest_match_as_legal_meaning_proof",
    "preview_digest_as_full_artifact_digest",
)
SOURCE_WITNESS_METADATA_RULE_ID = "source_witness.typed_metadata_mapping"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DigestWitness:
    """Digest identity for a bounded source artifact or preview."""

    digest_algorithm: str
    digest: str

    def __post_init__(self) -> None:
        if not isinstance(self.digest_algorithm, str):
            raise TypeError("DigestWitness.digest_algorithm must be a string")
        if not isinstance(self.digest, str):
            raise TypeError("DigestWitness.digest must be a string")
        if not self.digest_algorithm:
            raise ValueError("DigestWitness.digest_algorithm is required")
        if not self.digest:
            raise ValueError("DigestWitness.digest is required")

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "digest_algorithm": self.digest_algorithm,
            "digest": self.digest,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceWitness:
    """Typed source footing for non-executable evidence and proof records."""

    source_role: str
    artifact_id: str = ""
    source_unit_id: str = ""
    locator: str = ""
    version_id: str = ""
    source_path: str = ""
    digest: DigestWitness | None = None
    bounded_preview: str = ""
    preview_digest: DigestWitness | None = None
    source_lane: str = ""
    metadata: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("source_role", self.source_role),
            ("artifact_id", self.artifact_id),
            ("source_unit_id", self.source_unit_id),
            ("locator", self.locator),
            ("version_id", self.version_id),
            ("source_path", self.source_path),
            ("bounded_preview", self.bounded_preview),
            ("source_lane", self.source_lane),
        ):
            if not isinstance(value, str):
                raise TypeError(f"SourceWitness.{field_name} must be a string")
        if not self.source_role:
            raise ValueError("SourceWitness.source_role is required")
        if self.digest is not None and not isinstance(self.digest, DigestWitness):
            raise ValueError("SourceWitness.digest must be a DigestWitness")
        if self.preview_digest is not None and not isinstance(
            self.preview_digest, DigestWitness
        ):
            raise ValueError("SourceWitness.preview_digest must be a DigestWitness")
        object.__setattr__(
            self,
            "metadata",
            _freeze_metadata(self.metadata),
        )

    def to_dict(self) -> dict[str, WireValue]:
        payload = _wire_mapping(self.metadata, path="SourceWitness.metadata")
        payload.update(
            {
                "source_role": self.source_role,
                "artifact_id": self.artifact_id,
                "source_unit_id": self.source_unit_id,
                "locator": self.locator,
                "version_id": self.version_id,
                "source_path": self.source_path,
                "bounded_preview": self.bounded_preview,
                "source_lane": self.source_lane,
            }
        )
        if self.digest is not None:
            payload["digest_witness"] = self.digest.to_dict()
            payload["digest_algorithm"] = self.digest.digest_algorithm
            payload["digest"] = self.digest.digest
        if self.preview_digest is not None:
            payload["preview_digest_witness"] = self.preview_digest.to_dict()
            payload["preview_digest_algorithm"] = self.preview_digest.digest_algorithm
            payload["preview_digest"] = self.preview_digest.digest
        return {key: value for key, value in payload.items() if value not in ("", None)}


def source_witness_from_mapping(
    row: Mapping[str, JsonValue],
    *,
    default_role: str,
    default_artifact_id: str = "",
    default_source_unit_id: str = "",
) -> SourceWitness:
    """Normalize a legacy source-witness mapping without discarding wire fields."""

    digest = _digest_witness(row)
    preview = _first_mapping_string(
        row,
        ("text_preview", "bounded_preview"),
        field_name="bounded_preview",
    )
    preview_digest = _preview_digest_witness(row, preview=preview)
    return SourceWitness(
        source_role=_first_mapping_string(
            row,
            ("source_role",),
            field_name="source_role",
        )
        or default_role,
        artifact_id=_first_mapping_string(
            row,
            ("artifact_id", "affecting_act_id"),
            field_name="artifact_id",
        )
        or default_artifact_id,
        source_unit_id=_first_mapping_string(
            row,
            ("source_unit_id", "affecting_provisions"),
            field_name="source_unit_id",
        )
        or default_source_unit_id,
        locator=_first_mapping_string(
            row,
            ("locator", "source_url"),
            field_name="locator",
        ),
        version_id=_first_mapping_string(
            row,
            ("version_id",),
            field_name="version_id",
        ),
        source_path=_first_mapping_string(
            row,
            ("source_path",),
            field_name="source_path",
        ),
        digest=digest,
        bounded_preview=preview,
        preview_digest=preview_digest,
        source_lane=_first_mapping_string(
            row,
            ("source_lane", "source_status"),
            field_name="source_lane",
        ),
        metadata=row,
    )


def source_witness_role_key(row: Mapping[str, JsonValue]) -> str:
    """Return a stable reporting key for a source witness role."""

    if not row:
        return "__missing__"
    return (
        require_mapping_string(
            row.get("source_role"),
            owner="SourceWitness",
            field_name="source_role",
            required=False,
        )
        or "unknown"
    )


def source_witness_digest_coverage(row: Mapping[str, JsonValue]) -> str:
    """Classify whether a source witness carries artifact and/or preview identity."""

    if not row:
        return "missing_source_witness"
    has_digest = bool(_mapping_digest(row, ("digest", "source_sha256"), "digest_witness"))
    has_preview_digest = bool(
        _mapping_digest(
            row,
            ("preview_digest", "text_preview_sha256"),
            "preview_digest_witness",
        )
    )
    if has_digest and has_preview_digest:
        return "artifact_and_preview_digest"
    if has_digest:
        return "artifact_digest"
    if has_preview_digest:
        return "preview_digest"
    return "missing_digest"


def source_witness_digest_coverage_counts(
    witnesses: Iterable[Mapping[str, JsonValue]],
) -> dict[str, int]:
    """Count digest coverage classes for direct source-witness mappings."""
    counts: dict[str, int] = {}
    for witness in witnesses:
        coverage = source_witness_digest_coverage(witness)
        counts[coverage] = (counts[coverage] if coverage in counts else 0) + 1
    return dict(sorted(counts.items()))


def nested_source_witness_digest_coverage_counts(
    rows: Iterable[Mapping[str, JsonValue]],
    *,
    field: str = "source_witness",
) -> dict[str, int]:
    """Count digest coverage classes for rows that carry a nested witness."""
    counts: dict[str, int] = {}
    for row in rows:
        witness = row.get(field)
        coverage = (
            source_witness_digest_coverage(witness)
            if isinstance(witness, Mapping)
            else "missing_source_witness"
        )
        counts[coverage] = (counts[coverage] if coverage in counts else 0) + 1
    return dict(sorted(counts.items()))


def source_witness_evidence_report(
    witnesses: SourceWitness | Mapping[str, JsonValue] | Sequence[SourceWitness | Mapping[str, JsonValue]],
    *,
    jurisdiction: str,
    report_kind: str = "source_witness",
    default_role: str = "source_witness",
) -> EvidenceSurfaceReport:
    """Project source witnesses into a shared passive report envelope."""

    rows = tuple(
        _source_witness_mapping(row, default_role=default_role)
        for row in _witness_sequence(witnesses)
    )
    report_rows = tuple(
        _source_witness_report_row(row, index=index)
        for index, row in enumerate(rows, start=1)
    )
    summary = {
        "source_witness_count": len(rows),
        "source_role_counts": _counts(str(row.get("source_role") or "") for row in rows),
        "source_lane_counts": _counts(
            str(row.get("source_lane") or "__blank__") for row in rows
        ),
        "digest_coverage_counts": source_witness_digest_coverage_counts(rows),
        "artifact_count": len(
            {
                str(row.get("artifact_id") or "")
                for row in rows
                if row.get("artifact_id")
            }
        ),
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.source_witness_report.v1",
        truth_claim="passive source witness identity and digest projections",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=report_rows,
        detail={
            "safe_default": "treat_source_witnesses_as_footing_not_replay_authority",
            "forbidden_shortcuts": _SOURCE_WITNESS_REPORT_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("source_witness",),
        },
    )


def _witness_sequence(
    value: SourceWitness
    | Mapping[str, JsonValue]
    | Sequence[SourceWitness | Mapping[str, JsonValue]],
) -> tuple[SourceWitness | Mapping[str, JsonValue], ...]:
    if isinstance(value, SourceWitness):
        return (value,)
    if isinstance(value, Mapping):
        return (
            require_string_key_mapping(
                value,
                owner="SourceWitness",
                field_name="witness",
                rule_id=SOURCE_WITNESS_METADATA_RULE_ID,
            ),
        )
    if isinstance(value, str | bytes):
        raise ValueError("source witness report requires witness mappings")
    if not isinstance(value, IterableABC):
        raise ValueError("source witness report requires witness mappings")
    items = tuple(value)
    validated: list[SourceWitness | Mapping[str, JsonValue]] = []
    for index, item in enumerate(items):
        if isinstance(item, SourceWitness):
            validated.append(item)
            continue
        if isinstance(item, Mapping):
            validated.append(
                require_string_key_mapping(
                    item,
                    owner="SourceWitness",
                    field_name=f"witness[{index}]",
                    rule_id=SOURCE_WITNESS_METADATA_RULE_ID,
                )
            )
            continue
        raise ValueError(
            "source witness report requires witness mappings; "
            f"item {index} has type {type(item).__name__}"
        )
    return tuple(validated)


def _source_witness_mapping(
    value: SourceWitness | Mapping[str, JsonValue],
    *,
    default_role: str,
) -> Mapping[str, JsonValue]:
    if isinstance(value, SourceWitness):
        return value.to_dict()
    return source_witness_from_mapping(value, default_role=default_role).to_dict()


def _source_witness_report_row(row: Mapping[str, JsonValue], *, index: int) -> Mapping[str, JsonValue]:
    row_id = _source_witness_row_id(row, index=index)
    return {
        **dict(row),
        "surface": "source_witness",
        "row_id": row_id,
        "subject_id": str(row.get("artifact_id") or row_id),
        "row_status": source_witness_digest_coverage(row),
        "witness_ref": row_id,
        "forbidden_shortcuts": _SOURCE_WITNESS_REPORT_FORBIDDEN_SHORTCUTS,
    }


def _source_witness_row_id(row: Mapping[str, JsonValue], *, index: int) -> str:
    parts = [
        str(row.get("source_role") or "source_witness"),
        str(row.get("artifact_id") or "unknown_artifact"),
        str(row.get("source_unit_id") or index),
    ]
    digest = _mapping_digest(row, ("digest", "source_sha256"), "digest_witness")
    identity_tail = digest or _source_witness_fallback_identity(row)
    if identity_tail:
        parts.append(identity_tail[:12])
    return ":".join(part.replace(":", "_").replace("/", "_") for part in parts if part)


def _source_witness_fallback_identity(row: Mapping[str, JsonValue]) -> str:
    preview_digest = _mapping_digest(
        row,
        ("preview_digest", "text_preview_sha256"),
        "preview_digest_witness",
    )
    if preview_digest:
        return preview_digest
    identity_parts = tuple(
        str(row.get(key) or "")
        for key in (
            "locator",
            "source_path",
            "version_id",
            "source_lane",
            "bounded_preview",
        )
    )
    if any(identity_parts):
        return hashlib.sha256("|".join(identity_parts).encode("utf-8")).hexdigest()
    return ""


def _digest_witness(row: Mapping[str, JsonValue]) -> DigestWitness | None:
    digest = _first_mapping_string(
        row,
        ("digest", "source_sha256"),
        field_name="digest",
    )
    if not digest:
        return None
    algorithm = (
        _first_mapping_string(
            row,
            ("digest_algorithm",),
            field_name="digest_algorithm",
        )
        or "sha256"
    )
    return DigestWitness(digest_algorithm=algorithm, digest=digest)


def _preview_digest_witness(
    row: Mapping[str, JsonValue],
    *,
    preview: str,
) -> DigestWitness | None:
    digest = _first_mapping_string(
        row,
        ("preview_digest", "text_preview_sha256"),
        field_name="preview_digest",
    )
    if not digest and preview:
        digest = hashlib.sha256(preview.encode("utf-8")).hexdigest()
    if not digest:
        return None
    algorithm = (
        _first_mapping_string(
            row,
            ("preview_digest_algorithm",),
            field_name="preview_digest_algorithm",
        )
        or "sha256"
    )
    return DigestWitness(digest_algorithm=algorithm, digest=digest)


def _mapping_digest(
    row: Mapping[str, JsonValue],
    flat_fields: tuple[str, ...],
    witness_field: str,
) -> str:
    field_name = "preview_digest" if witness_field == "preview_digest_witness" else "digest"
    for flat_field in flat_fields:
        digest = require_mapping_string(
            row.get(flat_field),
            owner="SourceWitness",
            field_name=field_name,
            required=False,
        )
        if digest:
            return digest
    witness = row.get(witness_field)
    if isinstance(witness, Mapping):
        return require_mapping_string(
            witness.get("digest"),
            owner="SourceWitness",
            field_name=field_name,
            required=False,
        )
    return ""


def _first_mapping_string(
    row: Mapping[str, JsonValue],
    fields: tuple[str, ...],
    *,
    field_name: str,
) -> str:
    for mapping_field in fields:
        value = require_mapping_string(
            row.get(mapping_field),
            owner="SourceWitness",
            field_name=field_name,
            required=False,
        )
        if value:
            return value
    return ""


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return dict(sorted(counts.items()))


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project source metadata through the exact public/storage wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


def _freeze_metadata(value: JsonValue | None) -> FrozenDict:
    metadata = require_string_key_mapping(
        value,
        owner="SourceWitness",
        field_name="metadata",
        rule_id=SOURCE_WITNESS_METADATA_RULE_ID,
    )
    _validate_metadata_keys(metadata, path="SourceWitness.metadata")
    return require_frozen_diagnostic_mapping(
        metadata,
        path="SourceWitness.metadata",
    )


def _validate_metadata_keys(value: JsonValue, *, path: str) -> None:
    if isinstance(value, Mapping):
        for key, inner in value.items():
            if type(key) is not str:
                raise TypeError(
                    f"{path} keys must be strings; "
                    f"rule_id={SOURCE_WITNESS_METADATA_RULE_ID}"
                )
            _validate_metadata_keys(inner, path=f"{path}.{key}")
        return
    if isinstance(value, list | tuple | set | frozenset):
        for index, inner in enumerate(value):
            _validate_metadata_keys(inner, path=f"{path}[{index}]")
