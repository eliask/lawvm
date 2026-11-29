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
    NZInstructionOccurrence,
    NZInstructionOccurrenceKind,
    NZInstructionOccurrenceOrigin,
    NZHistoryWitness,
    NZSourceDocument,
    NZSourceNode,
    NZTextSpan,
    _instruction_occurrence_words_agree,
    instruction_matches_source,
    parse_nz_source_document,
)
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    canonical_json_bytes,
)

NZ_SOURCE_DOCUMENT_SCHEMA_V1 = "lawvm.nz.source_document.v1"
NZ_SOURCE_DOCUMENT_SCHEMA_V2 = "lawvm.nz.source_document.v2"
NZ_SOURCE_DOCUMENT_SCHEMA = NZ_SOURCE_DOCUMENT_SCHEMA_V2
NZ_SOURCE_ARTIFACT_SCHEMA = "lawvm.nz.source_artifact.v0"
NZ_SOURCE_ARTIFACT_IDENTITY_SCHEMA = "lawvm.nz.source_artifact_identity.v0"
NZ_SOURCE_PARSER_SCHEMA_V1 = "lawvm.new_zealand.source_tree.v1"
NZ_SOURCE_PARSER_SCHEMA = "lawvm.new_zealand.source_tree.v2"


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
        previous_end = -1
        if type(node.body_text_spans) is not tuple:
            raise error_type(f"source artifact node[{index}].body_text_spans must be a tuple")
        for span in node.body_text_spans:
            if (
                type(span) is not NZTextSpan
                or type(span.start) is not int or type(span.end) is not int
                or not (0 <= span.start <= span.end <= len(node.text) and previous_end <= span.start)
                or type(span.layout_spaces) is not tuple
                or any(
                    type(offset) is not int or not 0 < offset < span.end - span.start - 1
                    or not span.is_punctuation_separator(node.text, span.start + offset)
                    for offset in span.layout_spaces
                )
                or tuple(sorted(set(span.layout_spaces))) != span.layout_spaces
            ):
                raise error_type(f"source artifact node[{index}].body_text_spans has an invalid body span")
            previous_end = span.end
        if type(node.history) is not tuple or type(node.amend_instructions) is not tuple:
            raise error_type(f"source artifact node[{index}] collections must be tuples")
        if not all(isinstance(row, NZHistoryWitness) for row in node.history):
            raise error_type(f"source artifact node[{index}].history has an invalid row")
        if not all(isinstance(row, NZAmendInstruction) for row in node.amend_instructions):
            raise error_type(f"source artifact node[{index}].amend_instructions has an invalid row")
        if not all(isinstance(row.occurrence, NZInstructionOccurrence) for row in node.amend_instructions):
            raise error_type(f"source artifact node[{index}].amend_instructions has an invalid occurrence")
        if not all(
            isinstance(row.occurrence.kind, NZInstructionOccurrenceKind)
            and isinstance(row.occurrence.origin, NZInstructionOccurrenceOrigin)
            and type(row.occurrence.governing_words) is str
            for row in node.amend_instructions
        ):
            raise error_type(f"source artifact node[{index}].amend_instructions has malformed occurrence data")
    if not all(isinstance(row, NZHistoryWitness) for row in document.document_history):
        raise error_type("source artifact document_history has an invalid row")


def _document_json(document: NZSourceDocument, *, schema: str) -> dict[str, Any]:
    _validate_document(document)
    if schema == NZ_SOURCE_DOCUMENT_SCHEMA_V2:
        if any(
            instruction.occurrence.origin is not NZInstructionOccurrenceOrigin.INSTRUCTION_WORDS_V2
            or not _instruction_occurrence_words_agree(
                instruction.occurrence.kind, instruction.occurrence.governing_words
            )
            or not instruction_matches_source(instruction)
            for node in document.nodes
            for instruction in node.amend_instructions
        ):
            raise NZSourceArtifactIntegrityError(
                "document-v2 encoding requires consistent instruction-word occurrence evidence"
            )
        return document.to_jsonable(include_nodes=True)
    if schema == NZ_SOURCE_DOCUMENT_SCHEMA_V1:
        return document_v1_json(document)
    raise NZSourceArtifactIntegrityError(f"unsupported NZ source document schema: {schema!r}")


def document_v1_json(document: NZSourceDocument) -> dict[str, Any]:
    """Serialize a document using the historical NZ source-account fields."""
    payload = document.to_jsonable(include_nodes=True)
    nodes = cast(list[dict[str, Any]], payload["nodes"])
    for node, node_payload in zip(document.nodes, nodes, strict=True):
        if node.body_text_spans:
            raise NZSourceArtifactIntegrityError("document-v1 encoding cannot bind operative body spans")
        node_payload.pop("body_text_spans")
        instruction_payloads = cast(list[dict[str, Any]], node_payload["amend_instructions"])
        for instruction, instruction_payload in zip(node.amend_instructions, instruction_payloads, strict=True):
            if (
                instruction.occurrence.origin is not NZInstructionOccurrenceOrigin.LEGACY_DOCUMENT_V1
                or instruction.occurrence.kind
                not in {NZInstructionOccurrenceKind.SINGLE, NZInstructionOccurrenceKind.EACH}
                or instruction.occurrence.governing_words
                or instruction.source_xml
            ):
                raise NZSourceArtifactIntegrityError(
                    "document-v1 encoding requires legacy single/each occurrence values"
                )
            instruction_payload.pop("occurrence")
            instruction_payload.pop("source_xml")
            instruction_payload["each_place"] = (
                instruction.occurrence.kind is NZInstructionOccurrenceKind.EACH
            )
    return payload


def _document_digest(document: NZSourceDocument, *, schema: str) -> str:
    return _digest(cast(JsonValue, _document_json(document, schema=schema)))


def _check_source_instructions(document: NZSourceDocument, original: NZSourceDocument) -> None:
    recorded = tuple(node for node in document.nodes if node.amend_instructions)
    published = tuple(node for node in original.nodes if node.amend_instructions)
    if recorded != published:
        raise NZSourceArtifactIntegrityError("document-v2 amendment instructions differ from the supplied XML source")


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
    document_schema: str = NZ_SOURCE_DOCUMENT_SCHEMA

    def __post_init__(self) -> None:
        if self.artifact_schema != NZ_SOURCE_ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported NZ source artifact schema: {self.artifact_schema!r}")
        if self.document_schema not in {NZ_SOURCE_DOCUMENT_SCHEMA_V1, NZ_SOURCE_DOCUMENT_SCHEMA_V2}:
            raise ValueError(f"unsupported NZ source document schema: {self.document_schema!r}")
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
        expected = _document_digest(self.document, schema=self.document_schema)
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
    ) -> NZSourceArtifactV0:
        if type(source_bytes) is not bytes:
            raise TypeError("NZSourceArtifactV0.from_document expects source_bytes as bytes")
        artifact = cls._from_parsed_source(source_bytes, document, parser_schema=parser_schema)
        original = parse_nz_source_document(
            source_bytes, xml_locator=document.xml_locator, version_id=document.version_id,
        )
        _check_source_instructions(artifact.document, original)
        return artifact

    @classmethod
    def _from_parsed_source(
        cls, source_bytes: bytes, document: NZSourceDocument, *, parser_schema: str,
    ) -> NZSourceArtifactV0:
        digest = _document_digest(document, schema=NZ_SOURCE_DOCUMENT_SCHEMA)
        identity = NZSourceArtifactIdentity(
            xml_locator=document.xml_locator,
            version_id=document.version_id,
            source_sha256=_sha256_bytes(source_bytes),
            source_byte_length=len(source_bytes),
            parser_schema=parser_schema,
        )
        return cls(identity=identity, document=document, document_sha256=digest)

    @classmethod
    def from_source_bytes(
        cls,
        source_bytes: bytes,
        *,
        xml_locator: str = "",
        version_id: str = "",
        parser_schema: str = NZ_SOURCE_PARSER_SCHEMA,
    ) -> NZSourceArtifactV0:
        document = parse_nz_source_document(
            source_bytes,
            xml_locator=xml_locator,
            version_id=version_id,
        )
        return cls._from_parsed_source(source_bytes, document, parser_schema=parser_schema)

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
            "document_schema": self.document_schema,
            "document": cast(JsonValue, _document_json(self.document, schema=self.document_schema)),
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
    ) -> NZSourceArtifactV0:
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
            document_schema = _string(row["document_schema"], path="artifact.document_schema")
            if document_schema not in {NZ_SOURCE_DOCUMENT_SCHEMA_V1, NZ_SOURCE_DOCUMENT_SCHEMA_V2}:
                raise NZSourceArtifactDecodeError("source document schema mismatch")
            identity = _decode_identity(row["identity"])
            document = _decode_document(row["document"], schema=document_schema)
            document_sha256 = _require_digest(row["document_sha256"], path="artifact.document_sha256")
            artifact = cls(
                identity=identity,
                document=document,
                document_sha256=document_sha256,
                artifact_schema=artifact_schema,
                document_schema=document_schema,
            )
        except NZSourceArtifactError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise NZSourceArtifactDecodeError("source artifact contains malformed fields") from exc
        if source_bytes is not None:
            artifact.verify_source_bytes(source_bytes)
            if document_schema == NZ_SOURCE_DOCUMENT_SCHEMA_V2:
                original = parse_nz_source_document(
                    source_bytes, xml_locator=identity.xml_locator, version_id=identity.version_id,
                )
                if identity.parser_schema == NZ_SOURCE_PARSER_SCHEMA and original != artifact.document:
                    raise NZSourceArtifactIntegrityError("document-v2 fields differ from the supplied XML source")
                _check_source_instructions(artifact.document, original)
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


def _decode_instruction(value: object, *, path: str, schema: str) -> NZAmendInstruction:
    row = _mapping(value, path=path)
    legacy = schema == NZ_SOURCE_DOCUMENT_SCHEMA_V1
    occurrence_field = "each_place" if legacy else "occurrence"
    _exact_keys(
        row,
        frozenset(
            {
                "target_citation",
                "verb",
                "old_text",
                "new_text",
                occurrence_field,
                "anchor_text",
                "insert_position",
                "omit_only",
            }
        ) | (frozenset() if legacy else {"source_xml"}),
        path=path,
    )
    occurrence_path = f"{path}.{occurrence_field}"
    occurrence = (
        _decode_v1_occurrence(row[occurrence_field], path=occurrence_path)
        if legacy
        else _decode_occurrence(row[occurrence_field], path=occurrence_path)
    )
    return NZAmendInstruction(
        target_citation=_string(row["target_citation"], path=f"{path}.target_citation"),
        verb=_string(row["verb"], path=f"{path}.verb"),
        old_text=_string(row["old_text"], path=f"{path}.old_text"),
        new_text=_string(row["new_text"], path=f"{path}.new_text"),
        occurrence=occurrence,
        anchor_text=_string(row["anchor_text"], path=f"{path}.anchor_text"),
        insert_position=_string(row["insert_position"], path=f"{path}.insert_position"),
        omit_only=_boolean(row["omit_only"], path=f"{path}.omit_only"),
        source_xml="" if legacy else _string(row["source_xml"], path=f"{path}.source_xml"),
    )


def _decode_v1_occurrence(value: object, *, path: str) -> NZInstructionOccurrence:
    kind = NZInstructionOccurrenceKind.EACH if _boolean(value, path=path) else NZInstructionOccurrenceKind.SINGLE
    return NZInstructionOccurrence(kind=kind, origin=NZInstructionOccurrenceOrigin.LEGACY_DOCUMENT_V1)


def _decode_occurrence(value: object, *, path: str) -> NZInstructionOccurrence:
    row = _mapping(value, path=path)
    _exact_keys(row, frozenset({"kind", "governing_words"}), path=path)
    kind_text = _string(row["kind"], path=f"{path}.kind")
    try:
        kind = NZInstructionOccurrenceKind(kind_text)
    except ValueError as exc:
        raise NZSourceArtifactDecodeError(f"{path}.kind is not a recognized occurrence kind") from exc
    words = _string(row["governing_words"], path=f"{path}.governing_words")
    if not _instruction_occurrence_words_agree(kind, words):
        raise NZSourceArtifactDecodeError(f"{path}.governing_words does not support {kind.value}")
    return NZInstructionOccurrence(
        kind=kind,
        governing_words=words,
        origin=NZInstructionOccurrenceOrigin.INSTRUCTION_WORDS_V2,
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


def _decode_node(value: object, *, path: str, schema: str) -> NZSourceNode:
    row = _mapping(value, path=path)
    span_fields = {"body_text_spans"} if schema == NZ_SOURCE_DOCUMENT_SCHEMA_V2 else set()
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
        ) | span_fields,
        path=path,
    )
    history = tuple(
        _decode_history(item, path=f"{path}.history[{index}]")
        for index, item in enumerate(_list(row["history"], path=f"{path}.history"))
    )
    instructions = tuple(
        _decode_instruction(item, path=f"{path}.amend_instructions[{index}]", schema=schema)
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
        body_text_spans=tuple(
            _decode_text_span(item, path=f"{path}.body_text_spans[{index}]")
            for index, item in enumerate(_list(row.get("body_text_spans", []), path=f"{path}.body_text_spans"))
        ),
    )


def _decode_text_span(value: object, *, path: str) -> NZTextSpan:
    row = _mapping(value, path=path)
    _exact_keys(row, frozenset({"start", "end", "layout_spaces"}), path=path)
    start, end = row["start"], row["end"]
    if type(start) is not int or type(end) is not int:
        raise NZSourceArtifactDecodeError(f"{path} must carry integer offsets")
    spaces = _list(row["layout_spaces"], path=f"{path}.layout_spaces")
    if not all(type(offset) is int for offset in spaces):
        raise NZSourceArtifactDecodeError(f"{path}.layout_spaces must carry integer offsets")
    return NZTextSpan(start=start, end=end, layout_spaces=tuple(cast(list[int], spaces)))


def _decode_document(value: object, *, schema: str) -> NZSourceDocument:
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
        _decode_node(item, path=f"artifact.document.nodes[{index}]", schema=schema)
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
    "NZ_SOURCE_DOCUMENT_SCHEMA_V1",
    "NZ_SOURCE_DOCUMENT_SCHEMA_V2",
    "NZ_SOURCE_PARSER_SCHEMA",
    "NZ_SOURCE_PARSER_SCHEMA_V1",
    "compare_nz_source_artifacts",
    "document_v1_json",
]
