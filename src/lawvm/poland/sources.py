"""Official-source identities for the first Poland frontend slice.

This module owns only the Polish ELI/Sejm acquisition boundary.  It does not
interpret Polish amendment language, create canonical effects, or authorize
replay.  Metadata and references remain source evidence until a later,
source-backed phase proves a semantic claim.

The official surfaces used here are:

* ``api.sejm.gov.pl/eli`` for machine-readable act metadata and structure;
* ``eli.gov.pl/eli`` for published (``ogl``), consolidated (``tj``), and
  codified (``uj``) text representations.

The ELI ``uj`` surface is explicitly codified text without legal force.  The
locator type therefore keeps the three variants distinct instead of choosing
one as a hidden default.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from hashlib import sha256
from typing import NoReturn, cast

from lawvm.core.frozen_values import freeze_mapping
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.corpus_store import resolve_farchive_path
from lawvm.poland.identifiers import PLPublicationRef, PLSourceManifestationKind
from lawvm.substrate.canonical_json import JsonValue

POLAND_SOURCE_SCHEMA = "lawvm.poland.source_metadata.v1"
POLAND_SOURCE_PARSER_SCHEMA = "lawvm.poland.sources.v1"
POLAND_DEFAULT_ARCHIVE = resolve_farchive_path(
    "poland.farchive", explicit_env="LAWVM_POLAND_FARCHIVE_DB"
)[0]
SEJM_ELI_API_BASE = "https://api.sejm.gov.pl/eli/acts"
ELI_WEB_BASE = "https://eli.gov.pl/eli"

_ACT_ID_RE = re.compile(r"(?P<publisher>[A-Z][A-Z0-9_-]*)/(?P<year>[0-9]{4})/(?P<position>[0-9]+)")
_API_ACT_PREFIX = f"{SEJM_ELI_API_BASE}/"
_ELI_ACT_PREFIX = f"{ELI_WEB_BASE}/"


class PolandTextVariant(StrEnum):
    """ELI text role; these are source roles, not replay authority."""

    PUBLISHED = "ogl"
    CONSOLIDATED = "tj"
    CODIFIED = "uj"


class PolandRepresentation(StrEnum):
    """A representation exposed by the official ELI surface."""

    HTML = "html"
    PDF = "pdf"


class PolandSourceRole(StrEnum):
    """Explicit source lane names used by inventory and witness rows."""

    API_METADATA = "api_metadata"
    API_STRUCTURE = "api_structure"
    PUBLISHED_TEXT = "published_text"
    CONSOLIDATED_TEXT = "consolidated_text"
    CODIFIED_TEXT = "codified_text"


class PolandMetadataParseError(ValueError):
    """A source metadata artifact could not be parsed without guessing."""

    def __init__(self, *, rule_id: str, path: str, reason: str, snippet: str = "") -> None:
        self.rule_id = rule_id
        self.path = path
        self.reason = reason
        self.snippet = snippet[:400]
        detail = f"{rule_id} at {path}: {reason}"
        if self.snippet:
            detail += f"; snippet={self.snippet!r}"
        super().__init__(detail)


def _snippet(value: object) -> str:
    if isinstance(value, bytes):
        return value[:400].decode("utf-8", errors="replace")
    return str(value)[:400]


def _fail(rule_id: str, path: str, reason: str, value: object = "") -> NoReturn:
    raise PolandMetadataParseError(
        rule_id=rule_id,
        path=path,
        reason=reason,
        snippet=_snippet(value) if value != "" else "",
    )


def _json_value(value: object, *, path: str) -> JsonValue:
    """Copy JSON decoder output into the canonical JSON value vocabulary."""

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        _fail(
            "POLAND.METADATA_NON_CANONICAL_VALUE",
            path,
            "floating-point values are not accepted in source metadata",
            value,
        )
    if isinstance(value, list):
        return [_json_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, Mapping):
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _fail("POLAND.METADATA_NON_STRING_KEY", path, "metadata object keys must be strings", key)
            result[key] = _json_value(item, path=f"{path}.{key}")
        return result
    _fail(
        "POLAND.METADATA_UNSUPPORTED_VALUE",
        path,
        f"unsupported decoded JSON value type {type(value).__name__}",
        value,
    )


def _json_object(value: object, *, path: str) -> dict[str, JsonValue]:
    if not isinstance(value, Mapping):
        _fail("POLAND.METADATA_OBJECT_REQUIRED", path, "expected a JSON object", value)
    converted = _json_value(value, path=path)
    if not isinstance(converted, dict):
        _fail("POLAND.METADATA_OBJECT_REQUIRED", path, "expected a JSON object", value)
    return cast(dict[str, JsonValue], converted)


def _required_string(row: Mapping[str, JsonValue], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        _fail("POLAND.METADATA_REQUIRED_STRING", key, "required non-empty string", value)
    return value


def _optional_string(row: Mapping[str, JsonValue], key: str) -> str:
    value = row.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        _fail("POLAND.METADATA_STRING_TYPE", key, "optional field must be a string", value)
    return value


def _required_int(row: Mapping[str, JsonValue], key: str) -> int:
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("POLAND.METADATA_REQUIRED_INTEGER", key, "required integer", value)
    return value


def _optional_int(row: Mapping[str, JsonValue], key: str) -> int | None:
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        _fail("POLAND.METADATA_INTEGER_TYPE", key, "optional field must be an integer", value)
    return value


def _optional_bool(row: Mapping[str, JsonValue], key: str) -> bool | None:
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, bool):
        _fail("POLAND.METADATA_BOOLEAN_TYPE", key, "optional field must be boolean", value)
    return value


def _optional_date(row: Mapping[str, JsonValue], key: str) -> str:
    value = _optional_string(row, key)
    if not value:
        return ""
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise PolandMetadataParseError(
            rule_id="POLAND.METADATA_DATE_FORMAT",
            path=key,
            reason="date must use ISO YYYY-MM-DD form",
            snippet=value,
        ) from exc
    return value


def _unique_object_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            _fail("POLAND.METADATA_DUPLICATE_KEY", key, "duplicate JSON object key", key)
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class PolandActId:
    """Stable ELI act identity ``{journal}/{year}/{position}``."""

    publisher: str
    year: int
    position: int

    def __post_init__(self) -> None:
        if not isinstance(self.publisher, str) or _ACT_ID_RE.fullmatch(f"{self.publisher}/0000/1") is None:
            raise ValueError("PolandActId.publisher must be an uppercase journal code")
        if self.year < 1918 or self.year > 9999:
            raise ValueError("PolandActId.year must be in the ELI year range 1918..9999")
        if isinstance(self.position, bool) or self.position < 1:
            raise ValueError("PolandActId.position must be a positive integer")

    @classmethod
    def parse(cls, value: str) -> "PolandActId":
        if not isinstance(value, str):
            raise TypeError("PolandActId.parse expects a string")
        raw = value.strip()
        if raw.startswith(_API_ACT_PREFIX):
            raw = raw.removeprefix(_API_ACT_PREFIX)
        elif raw.startswith(_ELI_ACT_PREFIX):
            raw = raw.removeprefix(_ELI_ACT_PREFIX)
        raw = raw.strip("/")
        match = _ACT_ID_RE.fullmatch(raw)
        if match is None:
            raise ValueError(
                f"invalid Polish ELI act id {value!r}; expected JOURNAL/YYYY/POSITION"
            )
        return cls(
            publisher=match.group("publisher"),
            year=int(match.group("year")),
            position=int(match.group("position")),
        )

    @property
    def canonical(self) -> str:
        return f"{self.publisher}/{self.year}/{self.position}"


@dataclass(frozen=True, slots=True)
class PolandActLocator:
    """Official locators derived from one explicit act identity."""

    act_id: PolandActId

    @property
    def api_metadata(self) -> str:
        return f"{SEJM_ELI_API_BASE}/{self.act_id.canonical}"

    @property
    def api_structure(self) -> str:
        return f"{self.api_metadata}/struct"

    def api_text(self, representation: PolandRepresentation) -> str:
        return f"{self.api_metadata}/text.{representation.value}"

    def eli_text(self, variant: PolandTextVariant, representation: PolandRepresentation) -> str:
        return f"{ELI_WEB_BASE}/{self.act_id.canonical}/{variant.value}/pol/{representation.value}"


@dataclass(frozen=True, slots=True)
class PolandTextManifestation:
    """One ``texts[]`` entry from the official ELI metadata response."""

    file_name: str
    kind: str
    raw: Mapping[str, JsonValue]

    def __post_init__(self) -> None:
        if not self.file_name or not self.kind:
            raise ValueError("PolandTextManifestation requires file_name and kind")
        object.__setattr__(self, "raw", cast(Mapping[str, JsonValue], freeze_mapping(self.raw)))


@dataclass(frozen=True, slots=True)
class PolandActReference:
    """A source reference row; category semantics stay outside this parser."""

    category: str
    target_id: str
    effective_date: str
    article: str
    raw: Mapping[str, JsonValue]

    def __post_init__(self) -> None:
        if not self.category or not self.target_id:
            raise ValueError("PolandActReference requires category and target_id")
        object.__setattr__(self, "raw", cast(Mapping[str, JsonValue], freeze_mapping(self.raw)))


def _parse_references(row: Mapping[str, JsonValue]) -> tuple[PolandActReference, ...]:
    value = row.get("references")
    if value is None:
        return ()
    references = _json_object(value, path="references")
    parsed: list[PolandActReference] = []
    for category, entries in references.items():
        if not isinstance(entries, list):
            _fail("POLAND.METADATA_REFERENCE_LIST", f"references.{category}", "reference category must be an array", entries)
        for index, entry in enumerate(entries):
            reference = _json_object(entry, path=f"references.{category}[{index}]")
            target_id = _required_string(reference, "id")
            parsed.append(
                PolandActReference(
                    category=category,
                    target_id=target_id,
                    effective_date=_optional_string(reference, "date"),
                    article=_optional_string(reference, "art"),
                    raw=reference,
                )
            )
    return tuple(parsed)


def _parse_texts(row: Mapping[str, JsonValue]) -> tuple[PolandTextManifestation, ...]:
    value = row.get("texts")
    if value is None:
        return ()
    if not isinstance(value, list):
        _fail("POLAND.METADATA_TEXTS_LIST", "texts", "texts must be an array", value)
    parsed: list[PolandTextManifestation] = []
    for index, entry in enumerate(value):
        text_row = _json_object(entry, path=f"texts[{index}]")
        parsed.append(
            PolandTextManifestation(
                file_name=_required_string(text_row, "fileName"),
                kind=_required_string(text_row, "type"),
                raw=text_row,
            )
        )
    return tuple(parsed)


@dataclass(frozen=True, slots=True)
class PolandActMetadata:
    """Typed metadata from one official ``/eli/acts/{...}`` response.

    ``raw_payload`` is retained as a frozen JSON boundary so an API field that
    is not yet semantically owned cannot silently disappear from the account.
    """

    act_id: PolandActId
    address: str
    display_address: str
    title: str
    act_type: str
    announcement_date: str
    promulgation_date: str
    legal_status_date: str
    valid_from: str
    change_date: str
    entry_into_force: str
    expiration_date: str
    status: str
    in_force: str
    volume: int | None
    text_html: bool | None
    text_pdf: bool | None
    references: tuple[PolandActReference, ...]
    texts: tuple[PolandTextManifestation, ...]
    raw_payload: Mapping[str, JsonValue]

    def __post_init__(self) -> None:
        required_fields = (
            ("address", self.address),
            ("title", self.title),
            ("act_type", self.act_type),
        )
        for name, value in required_fields:
            if not isinstance(value, str) or not value:
                raise ValueError(f"PolandActMetadata.{name} is required")
        object.__setattr__(self, "raw_payload", cast(Mapping[str, JsonValue], freeze_mapping(self.raw_payload)))

    @classmethod
    def from_mapping(cls, value: Mapping[str, object]) -> "PolandActMetadata":
        row = _json_object(value, path="<root>")
        publisher = _required_string(row, "publisher")
        year = _required_int(row, "year")
        position = _required_int(row, "pos")
        try:
            act_id = PolandActId(publisher=publisher, year=year, position=position)
        except ValueError as exc:
            raise PolandMetadataParseError(
                rule_id="POLAND.METADATA_INVALID_ID",
                path="publisher/year/pos",
                reason=str(exc),
                snippet=f"{publisher}/{year}/{position}",
            ) from exc

        eli = _optional_string(row, "ELI")
        if eli:
            try:
                declared_id = PolandActId.parse(eli)
            except (TypeError, ValueError) as exc:
                raise PolandMetadataParseError(
                    rule_id="POLAND.METADATA_INVALID_ELI",
                    path="ELI",
                    reason=str(exc),
                    snippet=eli,
                ) from exc
            if declared_id != act_id:
                raise PolandMetadataParseError(
                    rule_id="POLAND.METADATA_ID_MISMATCH",
                    path="ELI",
                    reason=f"ELI {declared_id.canonical} does not match publisher/year/pos {act_id.canonical}",
                    snippet=eli,
                )

        return cls(
            act_id=act_id,
            address=_required_string(row, "address"),
            display_address=_optional_string(row, "displayAddress"),
            title=_required_string(row, "title"),
            act_type=_required_string(row, "type"),
            announcement_date=_optional_date(row, "announcementDate"),
            promulgation_date=_optional_date(row, "promulgation"),
            legal_status_date=_optional_date(row, "legalStatusDate"),
            valid_from=_optional_date(row, "validFrom"),
            change_date=_optional_string(row, "changeDate"),
            entry_into_force=_optional_date(row, "entryIntoForce"),
            expiration_date=_optional_date(row, "expirationDate"),
            status=_optional_string(row, "status"),
            in_force=_optional_string(row, "inForce"),
            volume=_optional_int(row, "volume"),
            text_html=_optional_bool(row, "textHTML"),
            text_pdf=_optional_bool(row, "textPDF"),
            references=_parse_references(row),
            texts=_parse_texts(row),
            raw_payload=row,
        )

    @classmethod
    def from_json_bytes(cls, source_bytes: bytes) -> "PolandActMetadata":
        return parse_poland_act_metadata_bytes(source_bytes)

    @property
    def locator(self) -> PolandActLocator:
        return PolandActLocator(self.act_id)

    @property
    def instrument_date(self) -> str:
        """API ``announcementDate`` mapped to the instrument/issuance date."""

        return self.announcement_date

    @property
    def publication_date(self) -> str:
        """API ``promulgation`` mapped to the publication date."""

        return self.promulgation_date

    @property
    def publication_ref(self) -> PLPublicationRef:
        """Publication identity retaining the API's optional volume axis."""

        return PLPublicationRef(
            publisher=self.act_id.publisher,
            year=self.act_id.year,
            position=self.act_id.position,
            volume=self.volume,
            eli_id=self.act_id.canonical,
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_SOURCE_SCHEMA,
            "act_id": self.act_id.canonical,
            "address": self.address,
            "display_address": self.display_address,
            "title": self.title,
            "act_type": self.act_type,
            "announcement_date": self.announcement_date,
            "promulgation_date": self.promulgation_date,
            "instrument_date": self.instrument_date,
            "publication_date": self.publication_date,
            "legal_status_date": self.legal_status_date,
            "valid_from": self.valid_from,
            "change_date": self.change_date,
            "entry_into_force": self.entry_into_force,
            "expiration_date": self.expiration_date,
            "status": self.status,
            "in_force": self.in_force,
            "volume": self.volume,
            "text_html": self.text_html,
            "text_pdf": self.text_pdf,
            "references": [
                {
                    "category": reference.category,
                    "target_id": reference.target_id,
                    "effective_date": reference.effective_date,
                    "article": reference.article,
                    "raw": cast(JsonValue, dict(reference.raw)),
                }
                for reference in self.references
            ],
            "texts": [
                {
                    "file_name": text.file_name,
                    "kind": text.kind,
                    "raw": cast(JsonValue, dict(text.raw)),
                }
                for text in self.texts
            ],
            "raw_payload": cast(JsonValue, dict(self.raw_payload)),
        }

    def source_witness(
        self,
        *,
        role: PolandSourceRole = PolandSourceRole.API_METADATA,
        source_bytes: bytes | None = None,
        bounded_preview: str = "",
    ) -> SourceWitness:
        digest = None
        if source_bytes is not None:
            digest = DigestWitness(
                digest_algorithm="sha256",
                digest=sha256(source_bytes).hexdigest(),
            )
        return SourceWitness(
            source_role=role.value,
            artifact_id=self.act_id.canonical,
            source_unit_id=self.act_id.canonical,
            locator=self.locator.api_metadata,
            version_id=self.change_date,
            digest=digest,
            bounded_preview=bounded_preview,
            source_lane="poland_eli_sejm_api",
            metadata={
                "canonical_act_id": self.act_id.canonical,
                "address": self.address,
                "status": self.status,
                "in_force": self.in_force,
                "replay_authorized": False,
                "source_manifestation_kind": PLSourceManifestationKind.ELI_METADATA.value,
            },
        )


def parse_poland_act_metadata_bytes(source_bytes: bytes) -> PolandActMetadata:
    """Parse one local API response; network acquisition is intentionally absent."""

    if type(source_bytes) is not bytes:
        raise TypeError("parse_poland_act_metadata_bytes expects bytes")
    try:
        decoded = source_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PolandMetadataParseError(
            rule_id="POLAND.METADATA_UTF8",
            path="<bytes>",
            reason="metadata response is not valid UTF-8",
            snippet=_snippet(source_bytes),
        ) from exc
    try:
        payload = json.loads(decoded, object_pairs_hook=_unique_object_pairs)
    except PolandMetadataParseError:
        raise
    except json.JSONDecodeError as exc:
        raise PolandMetadataParseError(
            rule_id="POLAND.METADATA_JSON_DECODE",
            path=f"line {exc.lineno}, column {exc.colno}",
            reason=exc.msg,
            snippet=decoded[max(0, exc.pos - 180) : exc.pos + 220],
        ) from exc
    if not isinstance(payload, Mapping):
        _fail("POLAND.METADATA_OBJECT_REQUIRED", "<root>", "metadata response must be a JSON object", payload)
    return PolandActMetadata.from_mapping(cast(Mapping[str, object], payload))


def source_role_for_variant(variant: PolandTextVariant) -> PolandSourceRole:
    """Map an explicit ELI variant to a source-lane role."""

    if variant is PolandTextVariant.PUBLISHED:
        return PolandSourceRole.PUBLISHED_TEXT
    if variant is PolandTextVariant.CONSOLIDATED:
        return PolandSourceRole.CONSOLIDATED_TEXT
    if variant is PolandTextVariant.CODIFIED:
        return PolandSourceRole.CODIFIED_TEXT
    raise ValueError(f"unsupported Poland text variant: {variant!r}")


__all__ = [
    "ELI_WEB_BASE",
    "POLAND_DEFAULT_ARCHIVE",
    "POLAND_SOURCE_PARSER_SCHEMA",
    "POLAND_SOURCE_SCHEMA",
    "PolandActId",
    "PolandActLocator",
    "PolandActMetadata",
    "PolandActReference",
    "PolandMetadataParseError",
    "PolandRepresentation",
    "PolandSourceRole",
    "PolandTextManifestation",
    "PolandTextVariant",
    "SEJM_ELI_API_BASE",
    "parse_poland_act_metadata_bytes",
    "source_role_for_variant",
]
