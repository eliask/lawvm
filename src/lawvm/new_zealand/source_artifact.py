"""Detached, inert artifacts for the New Zealand parsed-source waist.

The NZ source tree is already a frozen, pure-data value.  This module gives
that value an explicit byte boundary so a later run-scoped cache can reuse it
without retaining an lxml root or silently turning a cache hit into replay
authority.  The codec is deliberately shadow-only for now: callers must still
choose the normal parser/replay path and compare the complete artifact before
promoting it to a cache hit.

The wire format is fail-closed.  It records the exact source-byte digest and
length, the parser/schema identity, the complete document (including summary,
history, and typed amendment instructions), and the document semantic digest.
Unknown fields, duplicate JSON keys, non-canonical encoding, summary drift, or
digest mismatches are rejected rather than repaired.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.new_zealand.source_tree import (
    NZAmendInstruction,
    NZHistoryWitness,
    NZSourceDocument,
    NZSourceNode,
    parse_nz_source_document,
)
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    JsonValue,
    canonical_json_bytes,
)

NZ_SOURCE_DOCUMENT_SCHEMA = "lawvm.nz.source_document.v1"
NZ_SOURCE_ARTIFACT_SCHEMA = "lawvm.nz.source_artifact.v0"
NZ_SOURCE_ARTIFACT_IDENTITY_SCHEMA = "lawvm.nz.source_artifact_identity.v0"
NZ_SOURCE_PARSER_SCHEMA = "lawvm.new_zealand.source_tree.v1"


class NZSourceArtifactError(ValueError):
    """Base class for typed detached-source artifact failures."""


class NZSourceArtifactDecodeError(NZSourceArtifactError):
    """The wire bytes are malformed, non-canonical, or schema-incompatible."""


class NZSourceArtifactIntegrityError(NZSourceArtifactError):
    """A decoded artifact does not match its declared source/document roots."""


def _sha256_bytes(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}"


def _digest(value: JsonValue) -> str:
    return _sha256_bytes(canonical_json_bytes(value))


def _require_digest(value: object, *, path: str) -> str:
    if type(value) is not str or not value.startswith("sha256:"):
        raise NZSourceArtifactDecodeError(f"{path} must be a sha256: digest")
    hex_part = value.removeprefix("sha256:")
    if len(hex_part) != 64 or any(char not in "0123456789abcdef" for char in hex_part):
        raise NZSourceArtifactDecodeError(f"{path} must be a lowercase sha256: digest")
    return value


def _mapping(value: object, *, path: str) -> dict[str, object]:
    if type(value) is not dict:
        raise NZSourceArtifactDecodeError(f"{path} must be a JSON object")
    return cast(dict[str, object], value)


def _list(value: object, *, path: str) -> list[object]:
    if type(value) is not list:
        raise NZSourceArtifactDecodeError(f"{path} must be a JSON array")
    return cast(list[object], value)


def _string(value: object, *, path: str) -> str:
    if type(value) is not str:
        raise NZSourceArtifactDecodeError(f"{path} must be a string")
    return value


def _boolean(value: object, *, path: str) -> bool:
    if type(value) is not bool:
        raise NZSourceArtifactDecodeError(f"{path} must be a boolean")
    return value


def _non_negative_int(value: object, *, path: str) -> int:
    if type(value) is not int or value < 0:
        raise NZSourceArtifactDecodeError(f"{path} must be a non-negative integer")
    return value


def _exact_keys(row: Mapping[str, object], expected: frozenset[str], *, path: str) -> None:
    actual = frozenset(row)
    if actual != expected:
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        details: list[str] = []
        if missing:
            details.append(f"missing={missing!r}")
        if unknown:
            details.append(f"unknown={unknown!r}")
        raise NZSourceArtifactDecodeError(f"{path} fields mismatch ({', '.join(details)})")


def _string_tuple(value: object, *, path: str) -> tuple[str, ...]:
    return tuple(
        _string(item, path=f"{path}[{index}]")
        for index, item in enumerate(_list(value, path=path))
    )


def _freeze_document(document: NZSourceDocument) -> NZSourceDocument:
    """Copy the only mutable nested container in the source document.

    Nodes, paths, histories, and instructions are tuples/frozen carriers.  The
    parser's metadata mapping is currently a dict, so detached artifacts use a
    mapping proxy to make a decoded value genuinely immutable.
    """

    return NZSourceDocument(
        xml_locator=document.xml_locator,
        version_id=document.version_id,
        metadata=MappingProxyType(dict(document.metadata)),
        nodes=tuple(document.nodes),
        document_history=tuple(document.document_history),
    )


def _validate_document(document: NZSourceDocument, *, error_type: type[Exception] = NZSourceArtifactIntegrityError) -> None:
    if not isinstance(document, NZSourceDocument):
        raise error_type("source artifact document must be NZSourceDocument")
    if type(document.xml_locator) is not str or type(document.version_id) is not str:
        raise error_type("source artifact document identity fields must be strings")
    if not isinstance(document.metadata, Mapping):
        raise error_type("source artifact document metadata must be a mapping")
    for key, value in document.metadata.items():
        if type(key) is not str or type(value) is not str:
            raise error_type("source artifact metadata must contain only string pairs")
    if type(document.nodes) is not tuple or type(document.document_history) is not tuple:
        raise error_type("source artifact document collections must be tuples")
    for index, node in enumerate(document.nodes):
        if not isinstance(node, NZSourceNode):
            raise error_type(f"source artifact node[{index}] is not NZSourceNode")
        if type(node.path) is not tuple or not all(type(part) is str for part in node.path):
            raise error_type(f"source artifact node[{index}].path is not a string tuple")
        if type(node.history) is not tuple or type(node.amend_instructions) is not tuple:
            raise error_type(f"source artifact node[{index}] collections must be tuples")
        if not all(isinstance(row, NZHistoryWitness) for row in node.history):
            raise error_type(f"source artifact node[{index}].history has an invalid row")
        if not all(isinstance(row, NZAmendInstruction) for row in node.amend_instructions):
            raise error_type(f"source artifact node[{index}].amend_instructions has an invalid row")
    if not all(isinstance(row, NZHistoryWitness) for row in document.document_history):
        raise error_type("source artifact document_history has an invalid row")


def _document_json(document: NZSourceDocument) -> dict[str, Any]:
    _validate_document(document)
    return document.to_jsonable(include_nodes=True)


def _document_digest(document: NZSourceDocument) -> str:
    return _digest(cast(JsonValue, _document_json(document)))


@dataclass(frozen=True, slots=True)
class NZSourceArtifactIdentity:
    """Exact input identity for one detached parsed-source artifact."""

    xml_locator: str
    version_id: str
    source_sha256: str
    source_byte_length: int
    parser_schema: str = NZ_SOURCE_PARSER_SCHEMA

    def __post_init__(self) -> None:
        if type(self.xml_locator) is not str or type(self.version_id) is not str:
            raise ValueError("NZSourceArtifactIdentity locator/version must be strings")
        if type(self.parser_schema) is not str or not self.parser_schema:
            raise ValueError("NZSourceArtifactIdentity.parser_schema is required")
        _require_digest(self.source_sha256, path="NZSourceArtifactIdentity.source_sha256")
        if type(self.source_byte_length) is not int or self.source_byte_length < 0:
            raise ValueError("NZSourceArtifactIdentity.source_byte_length must be non-negative")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_ARTIFACT_IDENTITY_SCHEMA,
            "parser_schema": self.parser_schema,
            "xml_locator": self.xml_locator,
            "version_id": self.version_id,
            "source_sha256": self.source_sha256,
            "source_byte_length": self.source_byte_length,
        }

    @property
    def digest(self) -> str:
        return _digest(cast(JsonValue, self.to_jsonable()))


@dataclass(frozen=True, slots=True)
class NZSourceArtifactV0:
    """Complete, immutable parsed-source artifact with no replay authority."""

    identity: NZSourceArtifactIdentity
    document: NZSourceDocument
    document_sha256: str
    artifact_schema: str = NZ_SOURCE_ARTIFACT_SCHEMA

    def __post_init__(self) -> None:
        if self.artifact_schema != NZ_SOURCE_ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported NZ source artifact schema: {self.artifact_schema!r}")
        if not isinstance(self.identity, NZSourceArtifactIdentity):
            raise TypeError("NZSourceArtifactV0.identity must be NZSourceArtifactIdentity")
        _validate_document(self.document)
        if (
            self.document.xml_locator != self.identity.xml_locator
            or self.document.version_id != self.identity.version_id
        ):
            raise NZSourceArtifactIntegrityError(
                "source artifact document identity does not match artifact identity"
            )
        expected = _document_digest(self.document)
        _require_digest(self.document_sha256, path="NZSourceArtifactV0.document_sha256")
        if expected != self.document_sha256:
            raise NZSourceArtifactIntegrityError(
                "source artifact document digest does not match the document"
            )
        object.__setattr__(self, "document", _freeze_document(self.document))

    @classmethod
    def from_document(
        cls,
        source_bytes: bytes,
        document: NZSourceDocument,
        *,
        parser_schema: str = NZ_SOURCE_PARSER_SCHEMA,
    ) -> "NZSourceArtifactV0":
        if type(source_bytes) is not bytes:
            raise TypeError("NZSourceArtifactV0.from_document expects source_bytes as bytes")
        _validate_document(document)
        frozen = _freeze_document(document)
        identity = NZSourceArtifactIdentity(
            xml_locator=frozen.xml_locator,
            version_id=frozen.version_id,
            source_sha256=_sha256_bytes(source_bytes),
            source_byte_length=len(source_bytes),
            parser_schema=parser_schema,
        )
        return cls(
            identity=identity,
            document=frozen,
            document_sha256=_document_digest(frozen),
        )

    @classmethod
    def from_source_bytes(
        cls,
        source_bytes: bytes,
        *,
        xml_locator: str = "",
        version_id: str = "",
        parser_schema: str = NZ_SOURCE_PARSER_SCHEMA,
    ) -> "NZSourceArtifactV0":
        document = parse_nz_source_document(
            source_bytes,
            xml_locator=xml_locator,
            version_id=version_id,
        )
        return cls.from_document(source_bytes, document, parser_schema=parser_schema)

    @property
    def source_sha256(self) -> str:
        return self.identity.source_sha256

    @property
    def cache_key(self) -> str:
        """Stable input-addressed key; this is not a replay permit."""

        return self.identity.digest

    @property
    def artifact_digest(self) -> str:
        return _sha256_bytes(self.to_bytes())

    def verify_source_bytes(self, source_bytes: bytes) -> None:
        if type(source_bytes) is not bytes:
            raise TypeError("NZSourceArtifactV0.verify_source_bytes expects bytes")
        actual = _sha256_bytes(source_bytes)
        if len(source_bytes) != self.identity.source_byte_length or actual != self.source_sha256:
            raise NZSourceArtifactIntegrityError(
                "source bytes do not match the detached artifact identity"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "artifact_schema": self.artifact_schema,
            "identity": self.identity.to_jsonable(),
            "document_schema": NZ_SOURCE_DOCUMENT_SCHEMA,
            "document": cast(JsonValue, _document_json(self.document)),
            "document_sha256": self.document_sha256,
        }

    def to_bytes(self) -> bytes:
        return canonical_json_bytes(cast(JsonValue, self.to_jsonable()))

    @classmethod
    def from_bytes(
        cls,
        raw: bytes,
        *,
        source_bytes: bytes | None = None,
    ) -> "NZSourceArtifactV0":
        if type(raw) is not bytes:
            raise TypeError("NZSourceArtifactV0.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
            )
        except UnicodeDecodeError as exc:
            raise NZSourceArtifactDecodeError("source artifact is not UTF-8") from exc
        except json.JSONDecodeError as exc:
            raise NZSourceArtifactDecodeError("source artifact is not valid JSON") from exc
        except _DuplicateKeyError as exc:
            raise NZSourceArtifactDecodeError(str(exc)) from exc
        if type(decoded) is not dict:
            raise NZSourceArtifactDecodeError("source artifact root must be a JSON object")
        try:
            if canonical_json_bytes(cast(JsonValue, decoded)) != raw:
                raise NZSourceArtifactDecodeError("source artifact is not canonical JSON")
        except CanonicalJsonError as exc:
            raise NZSourceArtifactDecodeError("source artifact contains a non-canonical value") from exc

        try:
            row = _mapping(decoded, path="artifact")
            _exact_keys(
                row,
                frozenset({"artifact_schema", "identity", "document_schema", "document", "document_sha256"}),
                path="artifact",
            )
            artifact_schema = _string(row["artifact_schema"], path="artifact.artifact_schema")
            if artifact_schema != NZ_SOURCE_ARTIFACT_SCHEMA:
                raise NZSourceArtifactDecodeError("source artifact schema mismatch")
            if _string(row["document_schema"], path="artifact.document_schema") != NZ_SOURCE_DOCUMENT_SCHEMA:
                raise NZSourceArtifactDecodeError("source document schema mismatch")
            identity = _decode_identity(row["identity"])
            document = _decode_document(row["document"])
            document_sha256 = _require_digest(row["document_sha256"], path="artifact.document_sha256")
            artifact = cls(
                identity=identity,
                document=document,
                document_sha256=document_sha256,
                artifact_schema=artifact_schema,
            )
        except NZSourceArtifactError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise NZSourceArtifactDecodeError("source artifact contains malformed fields") from exc
        if source_bytes is not None:
            artifact.verify_source_bytes(source_bytes)
        return artifact


ComparisonField = Literal["identity", "document", "document_digest"]


@dataclass(frozen=True, slots=True)
class NZSourceArtifactMismatch:
    field: ComparisonField
    expected: str
    actual: str


@dataclass(frozen=True, slots=True)
class NZSourceArtifactComparison:
    equivalent: bool
    mismatches: tuple[NZSourceArtifactMismatch, ...] = ()

    def __post_init__(self) -> None:
        if self.equivalent and self.mismatches:
            raise ValueError("an equivalent source-artifact comparison cannot carry mismatches")
        if not self.equivalent and not self.mismatches:
            raise ValueError("a non-equivalent source-artifact comparison needs mismatches")


def compare_nz_source_artifacts(
    expected: NZSourceArtifactV0,
    actual: NZSourceArtifactV0,
) -> NZSourceArtifactComparison:
    """Compare all source-artifact planes represented by this codec."""

    if not isinstance(expected, NZSourceArtifactV0) or not isinstance(actual, NZSourceArtifactV0):
        raise TypeError("compare_nz_source_artifacts expects NZSourceArtifactV0 values")
    mismatches: list[NZSourceArtifactMismatch] = []
    if expected.identity != actual.identity:
        mismatches.append(NZSourceArtifactMismatch("identity", expected.cache_key, actual.cache_key))
    if expected.document != actual.document:
        mismatches.append(
            NZSourceArtifactMismatch("document", expected.document_sha256, actual.document_sha256)
        )
    if expected.document_sha256 != actual.document_sha256:
        mismatches.append(
            NZSourceArtifactMismatch("document_digest", expected.document_sha256, actual.document_sha256)
        )
    if mismatches:
        return NZSourceArtifactComparison(False, tuple(mismatches))
    return NZSourceArtifactComparison(True)


class _DuplicateKeyError(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def _decode_identity(value: object) -> NZSourceArtifactIdentity:
    row = _mapping(value, path="artifact.identity")
    _exact_keys(
        row,
        frozenset({"schema", "parser_schema", "xml_locator", "version_id", "source_sha256", "source_byte_length"}),
        path="artifact.identity",
    )
    schema = _string(row["schema"], path="artifact.identity.schema")
    if schema != NZ_SOURCE_ARTIFACT_IDENTITY_SCHEMA:
        raise NZSourceArtifactDecodeError("source artifact identity schema mismatch")
    return NZSourceArtifactIdentity(
        xml_locator=_string(row["xml_locator"], path="artifact.identity.xml_locator"),
        version_id=_string(row["version_id"], path="artifact.identity.version_id"),
        source_sha256=_require_digest(row["source_sha256"], path="artifact.identity.source_sha256"),
        source_byte_length=_non_negative_int(
            row["source_byte_length"], path="artifact.identity.source_byte_length"
        ),
        parser_schema=_string(row["parser_schema"], path="artifact.identity.parser_schema"),
    )


def _decode_instruction(value: object, *, path: str) -> NZAmendInstruction:
    row = _mapping(value, path=path)
    _exact_keys(
        row,
        frozenset(
            {
                "target_citation",
                "verb",
                "old_text",
                "new_text",
                "each_place",
                "anchor_text",
                "insert_position",
                "omit_only",
            }
        ),
        path=path,
    )
    return NZAmendInstruction(
        target_citation=_string(row["target_citation"], path=f"{path}.target_citation"),
        verb=_string(row["verb"], path=f"{path}.verb"),
        old_text=_string(row["old_text"], path=f"{path}.old_text"),
        new_text=_string(row["new_text"], path=f"{path}.new_text"),
        each_place=_boolean(row["each_place"], path=f"{path}.each_place"),
        anchor_text=_string(row["anchor_text"], path=f"{path}.anchor_text"),
        insert_position=_string(row["insert_position"], path=f"{path}.insert_position"),
        omit_only=_boolean(row["omit_only"], path=f"{path}.omit_only"),
    )


def _decode_history(value: object, *, path: str) -> NZHistoryWitness:
    row = _mapping(value, path=path)
    _exact_keys(
        row,
        frozenset(
            {
                "xml_id",
                "xml_path",
                "text",
                "amended_provision",
                "operation",
                "amendment_date",
                "amendment_date_iso",
                "amending_provisions",
                "amending_provision_hrefs",
                "amending_legislation",
                "amending_work_id",
                "defined_term",
                "recovery_rule_id",
            }
        ),
        path=path,
    )
    return NZHistoryWitness(
        xml_id=_string(row["xml_id"], path=f"{path}.xml_id"),
        xml_path=_string(row["xml_path"], path=f"{path}.xml_path"),
        text=_string(row["text"], path=f"{path}.text"),
        amended_provision=_string(row["amended_provision"], path=f"{path}.amended_provision"),
        operation=_string(row["operation"], path=f"{path}.operation"),
        amendment_date=_string(row["amendment_date"], path=f"{path}.amendment_date"),
        amendment_date_iso=_string(row["amendment_date_iso"], path=f"{path}.amendment_date_iso"),
        amending_provisions=_string_tuple(row["amending_provisions"], path=f"{path}.amending_provisions"),
        amending_provision_hrefs=_string_tuple(
            row["amending_provision_hrefs"], path=f"{path}.amending_provision_hrefs"
        ),
        amending_legislation=_string(row["amending_legislation"], path=f"{path}.amending_legislation"),
        amending_work_id=_string(row["amending_work_id"], path=f"{path}.amending_work_id"),
        defined_term=_string(row["defined_term"], path=f"{path}.defined_term"),
        recovery_rule_id=_string(row["recovery_rule_id"], path=f"{path}.recovery_rule_id"),
    )


def _decode_node(value: object, *, path: str) -> NZSourceNode:
    row = _mapping(value, path=path)
    _exact_keys(
        row,
        frozenset(
            {
                "kind",
                "path",
                "xml_id",
                "xml_path",
                "source_zone",
                "label",
                "heading",
                "deletion_status",
                "text",
                "history",
                "amend_instructions",
            }
        ),
        path=path,
    )
    history = tuple(
        _decode_history(item, path=f"{path}.history[{index}]")
        for index, item in enumerate(_list(row["history"], path=f"{path}.history"))
    )
    instructions = tuple(
        _decode_instruction(item, path=f"{path}.amend_instructions[{index}]")
        for index, item in enumerate(_list(row["amend_instructions"], path=f"{path}.amend_instructions"))
    )
    return NZSourceNode(
        kind=_string(row["kind"], path=f"{path}.kind"),
        path=_string_tuple(row["path"], path=f"{path}.path"),
        xml_id=_string(row["xml_id"], path=f"{path}.xml_id"),
        xml_path=_string(row["xml_path"], path=f"{path}.xml_path"),
        source_zone=_string(row["source_zone"], path=f"{path}.source_zone"),
        label=_string(row["label"], path=f"{path}.label"),
        heading=_string(row["heading"], path=f"{path}.heading"),
        deletion_status=_string(row["deletion_status"], path=f"{path}.deletion_status"),
        text=_string(row["text"], path=f"{path}.text"),
        history=history,
        amend_instructions=instructions,
    )


def _decode_document(value: object) -> NZSourceDocument:
    row = _mapping(value, path="artifact.document")
    _exact_keys(
        row,
        frozenset({"xml_locator", "version_id", "metadata", "summary", "document_history", "nodes"}),
        path="artifact.document",
    )
    metadata_row = _mapping(row["metadata"], path="artifact.document.metadata")
    metadata: dict[str, str] = {}
    for key, item in metadata_row.items():
        metadata[key] = _string(item, path=f"artifact.document.metadata.{key}")
    history = tuple(
        _decode_history(item, path=f"artifact.document.document_history[{index}]")
        for index, item in enumerate(
            _list(row["document_history"], path="artifact.document.document_history")
        )
    )
    nodes = tuple(
        _decode_node(item, path=f"artifact.document.nodes[{index}]")
        for index, item in enumerate(_list(row["nodes"], path="artifact.document.nodes"))
    )
    document = NZSourceDocument(
        xml_locator=_string(row["xml_locator"], path="artifact.document.xml_locator"),
        version_id=_string(row["version_id"], path="artifact.document.version_id"),
        metadata=MappingProxyType(metadata),
        nodes=nodes,
        document_history=history,
    )
    summary = _mapping(row["summary"], path="artifact.document.summary")
    if summary != document.summary():
        raise NZSourceArtifactDecodeError("source artifact document summary does not match nodes")
    _validate_document(document, error_type=NZSourceArtifactDecodeError)
    return document


__all__ = [
    "NZSourceArtifactComparison",
    "NZSourceArtifactDecodeError",
    "NZSourceArtifactError",
    "NZSourceArtifactIdentity",
    "NZSourceArtifactIntegrityError",
    "NZSourceArtifactMismatch",
    "NZSourceArtifactV0",
    "NZ_SOURCE_ARTIFACT_IDENTITY_SCHEMA",
    "NZ_SOURCE_ARTIFACT_SCHEMA",
    "NZ_SOURCE_DOCUMENT_SCHEMA",
    "NZ_SOURCE_PARSER_SCHEMA",
    "compare_nz_source_artifacts",
]
