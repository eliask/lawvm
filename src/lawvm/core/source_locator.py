"""Shared source locator read model.

This module separates source-location footing from manual-claim storage. Legacy
manual claims keep their compact locator shape, while core/frontends can project
the same facts into a richer locator with document, structural, byte-span, and
quote-hash fields.
"""

from dataclasses import dataclass, field, replace
from typing import final
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.provenance_graph import SourceRef
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_key_mapping,
)
from lawvm.contracts import WireValue, to_wire_jsonable

SOURCE_LOCATOR_DETAIL_RULE_ID = "source_locator.typed_detail_mapping"
SOURCE_LOCATOR_LEGACY_MAPPING_RULE_ID = "source_locator.legacy_mapping"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceLocator:
    """Locator for evidence within a source artifact."""

    jurisdiction: str
    artifact_kind: str
    source_id: str
    document_uri: str = ""
    structural_path: str = ""
    xpath: str = ""
    char_span: tuple[int, int] | None = None
    byte_span: tuple[int, int] | None = None
    artifact_digest: str = ""
    artifact_digest_algorithm: str = ""
    quote_hash: str = ""
    normalization_policy: str = ""
    statute_id: str = ""
    proposal_id: str = ""
    version_id: str = ""
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "jurisdiction", _required_string("jurisdiction", self.jurisdiction))
        object.__setattr__(self, "artifact_kind", _required_string("artifact_kind", self.artifact_kind))
        object.__setattr__(self, "source_id", _required_string("source_id", self.source_id))
        _optional_string("document_uri", self.document_uri)
        _optional_string("structural_path", self.structural_path)
        _optional_string("xpath", self.xpath)
        object.__setattr__(self, "char_span", _optional_span("char_span", self.char_span))
        object.__setattr__(self, "byte_span", _optional_span("byte_span", self.byte_span))
        artifact_digest = _optional_string("artifact_digest", self.artifact_digest)
        artifact_digest_algorithm = _artifact_digest_algorithm(
            artifact_digest=artifact_digest,
            algorithm=_optional_string(
                "artifact_digest_algorithm", self.artifact_digest_algorithm
            ),
        )
        object.__setattr__(self, "artifact_digest", artifact_digest)
        object.__setattr__(self, "artifact_digest_algorithm", artifact_digest_algorithm)
        _optional_string("quote_hash", self.quote_hash)
        _optional_string("normalization_policy", self.normalization_policy)
        _optional_string("statute_id", self.statute_id)
        _optional_string("proposal_id", self.proposal_id)
        _optional_string("version_id", self.version_id)
        detail = require_string_key_mapping(
            self.detail,
            owner="SourceLocator",
            field_name="detail",
            rule_id=SOURCE_LOCATOR_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(detail, path="SourceLocator.detail"),
        )

    def with_fields(self, **changes: object) -> "SourceLocator":
        """Named successor: patch init fields; re-runs digest-algorithm normalize."""
        allowed = {
            "jurisdiction",
            "artifact_kind",
            "source_id",
            "document_uri",
            "structural_path",
            "xpath",
            "char_span",
            "byte_span",
            "artifact_digest",
            "artifact_digest_algorithm",
            "quote_hash",
            "normalization_policy",
            "statute_id",
            "proposal_id",
            "version_id",
            "detail",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "SourceLocator.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, WireValue]:
        detail_wire = _wire_mapping(self.detail, path="SourceLocator.detail")
        payload: dict[str, WireValue] = {
            "jurisdiction": self.jurisdiction,
            "artifact_kind": self.artifact_kind,
            "source_id": self.source_id,
            "document_uri": self.document_uri,
            "structural_path": self.structural_path,
            "xpath": self.xpath,
            "char_span": list(self.char_span) if self.char_span is not None else None,
            "byte_span": list(self.byte_span) if self.byte_span is not None else None,
            "artifact_digest": self.artifact_digest,
            "artifact_digest_algorithm": self.artifact_digest_algorithm,
            "quote_hash": self.quote_hash,
            "normalization_policy": self.normalization_policy,
            "statute_id": self.statute_id,
            "proposal_id": self.proposal_id,
            "version_id": self.version_id,
            "detail": detail_wire,
        }
        return {key: value for key, value in payload.items() if value not in ("", None, {}, [])}


def source_locator_from_legacy_manual_locator(
    legacy: Mapping[str, JsonValue],
    *,
    jurisdiction: str,
    document_uri: str = "",
    structural_path: str = "",
    xpath: str = "",
    char_span: tuple[int, int] | None = None,
    byte_span: tuple[int, int] | None = None,
    quote_hash: str = "",
    normalization_policy: str = "legacy_manual_claim_source_locator.v1",
) -> SourceLocator:
    """Project a legacy manual-claims source locator into the shared shape."""

    legacy_mapping = require_string_key_mapping(
        legacy,
        owner="SourceLocator",
        field_name="legacy",
        rule_id=SOURCE_LOCATOR_LEGACY_MAPPING_RULE_ID,
    )
    statute_id = require_mapping_string(
        legacy_mapping.get("statute_id"),
        owner="SourceLocator",
        field_name="statute_id",
        required=False,
    )
    proposal_id = require_mapping_string(
        legacy_mapping.get("he_id"),
        owner="SourceLocator",
        field_name="proposal_id",
        required=False,
    )
    artifact_kind = require_mapping_string(
        legacy_mapping.get("artifact_kind"),
        owner="SourceLocator",
        field_name="artifact_kind",
        required=False,
    )
    version_id = require_mapping_string(
        legacy_mapping.get("version_id"),
        owner="SourceLocator",
        field_name="version_id",
        required=False,
    )
    source_id = _source_id(
        artifact_kind=artifact_kind,
        statute_id=statute_id,
        proposal_id=proposal_id,
        document_uri=document_uri,
    )
    legacy_detail = require_frozen_diagnostic_mapping(
        {"legacy_manual_claim_locator": dict(legacy_mapping)},
        path="SourceLocator.detail",
    )
    return SourceLocator(
        jurisdiction=jurisdiction,
        artifact_kind=artifact_kind,
        source_id=source_id,
        document_uri=document_uri,
        structural_path=structural_path,
        xpath=xpath,
        char_span=char_span,
        byte_span=byte_span,
        quote_hash=quote_hash,
        normalization_policy=normalization_policy,
        statute_id=statute_id,
        proposal_id=proposal_id,
        version_id=version_id,
        detail=legacy_detail,
    )


def source_ref_from_locator(
    locator: SourceLocator,
    *,
    artifact_digest: str = "",
    bounded_quote_hash: str = "",
    byte_range: tuple[int, int] | None = None,
) -> SourceRef:
    """Convert a shared locator into provenance-graph ``SourceRef`` footing."""

    digest = artifact_digest or locator.artifact_digest
    _validate_sha256_digest("artifact_digest", digest)
    if byte_range is not None:
        resolved_byte_range = _optional_span("byte_range", byte_range)
        if resolved_byte_range is None:
            raise ValueError("byte_range normalization produced None for non-None input")
    else:
        resolved_byte_range = locator.byte_span or (0, 0)
    return SourceRef(
        artifact_digest=_required_string("artifact_digest", digest),
        structural_locator=_structural_locator(locator),
        bounded_quote_hash=bounded_quote_hash or locator.quote_hash,
        normalization_policy_id=locator.normalization_policy or "source_locator.v1",
        byte_range=resolved_byte_range,
    )


def _source_id(
    *,
    artifact_kind: str,
    statute_id: str,
    proposal_id: str,
    document_uri: str,
) -> str:
    for value in (document_uri, statute_id, proposal_id):
        if value:
            return f"{artifact_kind}:{value}"
    return artifact_kind


def _structural_locator(locator: SourceLocator) -> str:
    for value in (locator.structural_path, locator.xpath, locator.document_uri, locator.source_id):
        if value:
            return value
    return locator.source_id


def _required_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"SourceLocator.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"SourceLocator.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"SourceLocator.{field_name} must be a string")
    return value


def _optional_span(field_name: str, value: tuple[int, int] | None) -> tuple[int, int] | None:
    if value is None:
        return None
    if type(value) is not tuple or len(value) != 2:
        raise TypeError(f"SourceLocator.{field_name} must be a 2-tuple")
    start, end = value
    if type(start) is not int or type(end) is not int:
        raise TypeError(f"SourceLocator.{field_name} values must be ints")
    if start < 0 or end < start:
        raise ValueError(f"SourceLocator.{field_name} must satisfy 0 <= start <= end")
    return (start, end)


def _artifact_digest_algorithm(*, artifact_digest: str, algorithm: str) -> str:
    if not artifact_digest:
        if algorithm:
            raise ValueError("SourceLocator.artifact_digest_algorithm requires artifact_digest")
        return ""
    if not algorithm:
        algorithm = "sha256"
    if algorithm != "sha256":
        raise ValueError("SourceLocator.artifact_digest_algorithm must be sha256")
    _validate_sha256_digest("artifact_digest", artifact_digest)
    return algorithm


def _validate_sha256_digest(field_name: str, value: str) -> None:
    if not value:
        raise ValueError(f"SourceLocator.{field_name} is required")
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"SourceLocator.{field_name} must be a lowercase sha256 digest")


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


__all__ = [
    "SourceLocator",
    "source_locator_from_legacy_manual_locator",
    "source_ref_from_locator",
]
