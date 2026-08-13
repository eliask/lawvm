"""Acquisition-only Fedlex transport and farchive boundary.

Live HTTP is confined to this module.  Every response is either archived as
exact bytes with a typed artifact witness or retained as a typed diagnostic;
the module never parses source text and never emits a legal operation.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from lawvm.corpus_store import resolve_farchive_path, validate_farchive_create_path
from lawvm.substrate.canonical_json import JsonValue
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHLanguage,
    CHManifestationRelation,
    CHSourceContractError,
    CHSourceRole,
    FEDLEX_SPARQL_ENDPOINT,
)

if TYPE_CHECKING:
    from farchive import Farchive


CH_FARCHIVE_NAME = "switzerland.farchive"
CH_FARCHIVE_ENV = "LAWVM_SWITZERLAND_FARCHIVE_DB"
CH_USER_AGENT = "LawVM/0.1 Switzerland source acquisition"


class CHStorageClass(StrEnum):
    """Low-cardinality byte-format buckets used by Farchive compression.

    These values describe the wire representation, not legal authority or
    artifact role.  Keeping the buckets format-shaped lets Farchive train
    useful zstd dictionaries without turning a source/provenance label into a
    hidden semantic classifier.
    """

    XML = "xml"
    PDF = "pdf"
    HTML = "html"
    JSON = "json"


def storage_class_for_media_type(media_type: str) -> str:
    """Map one concrete media type to its compression/storage bucket.

    Unknown media types are rejected when no explicit storage class is
    supplied.  Falling back to ``binary`` would hide a new wire format and
    defeat the purpose of format-scoped dictionaries.
    """

    if type(media_type) is not str or not media_type.strip():
        raise CHSourceContractError("ch_acquisition.storage_class_media_type_required")
    normalized = media_type.split(";", 1)[0].strip().lower()
    mapping = {
        "application/xml": CHStorageClass.XML.value,
        "text/xml": CHStorageClass.XML.value,
        "application/pdf": CHStorageClass.PDF.value,
        "text/html": CHStorageClass.HTML.value,
        "application/json": CHStorageClass.JSON.value,
        "application/sparql-results+json": CHStorageClass.JSON.value,
    }
    try:
        return mapping[normalized]
    except KeyError as exc:
        raise CHSourceContractError(
            f"ch_acquisition.storage_class_unmapped_media_type:{normalized}"
        ) from exc


class CHArchiveWriter(Protocol):
    """Narrow farchive surface used by acquisition and deterministic tests."""

    def get(self, locator: str, *, at: object | None = None) -> bytes | None: ...

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: object | None = None,
        storage_class: str | None = None,
        series_key: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class CHHttpResponse:
    status_code: int
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()
    content_type: str = ""
    transport_error: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def header(self, name: str) -> str:
        lowered = name.lower()
        for key, value in self.headers:
            if key.lower() == lowered:
                return value
        return ""


class CHTransport(Protocol):
    def get(self, url: str, *, accept: str, timeout_s: float) -> CHHttpResponse: ...


class UrllibCHTransport:
    """Small keyless HTTP boundary for Fedlex public endpoints."""

    def get(self, url: str, *, accept: str, timeout_s: float) -> CHHttpResponse:
        request = Request(url)
        request.add_header("User-Agent", CH_USER_AGENT)
        request.add_header("Accept", accept)
        try:
            with urlopen(request, timeout=timeout_s) as response:
                headers = tuple((str(key), str(value)) for key, value in response.headers.items())
                return CHHttpResponse(
                    status_code=response.getcode(),
                    body=response.read(),
                    headers=headers,
                    content_type=response.headers.get("Content-Type", ""),
                )
        except HTTPError as exc:
            headers = tuple((str(key), str(value)) for key, value in exc.headers.items())
            return CHHttpResponse(
                status_code=exc.code,
                body=exc.read(),
                headers=headers,
                content_type=exc.headers.get("Content-Type", ""),
            )
        except (URLError, TimeoutError, OSError) as exc:
            reason = str(getattr(exc, "reason", exc))
            return CHHttpResponse(
                status_code=0,
                body=reason.encode("utf-8", "replace"),
                transport_error=reason,
            )


@dataclass(frozen=True, slots=True)
class CHArtifactAcquisitionRequest:
    """Metadata needed to bind one fetched exemplar to a source identity."""

    work_uri: str
    expression_uri: str
    manifestation_uri: str
    exemplar_uri: str
    exemplar_relation: CHManifestationRelation
    language: CHLanguage
    source_role: CHSourceRole
    artifact_role: CHArtifactRole
    archive_locator: str
    accept: str
    expected_media_type: str = ""
    storage_class: str | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.exemplar_relation, CHManifestationRelation):
            raise CHSourceContractError("ch_acquisition.invalid_enum:exemplar_relation")
        if not isinstance(self.language, CHLanguage):
            raise CHSourceContractError("ch_acquisition.invalid_enum:language")
        if not isinstance(self.source_role, CHSourceRole):
            raise CHSourceContractError("ch_acquisition.invalid_enum:source_role")
        if not isinstance(self.artifact_role, CHArtifactRole):
            raise CHSourceContractError("ch_acquisition.invalid_enum:artifact_role")
        if type(self.expected_media_type) is not str or self.expected_media_type != self.expected_media_type.strip():
            raise CHSourceContractError("ch_acquisition.invalid_media_type:expected_media_type")
        if self.storage_class is None:
            if not self.expected_media_type:
                raise CHSourceContractError(
                    "ch_acquisition.storage_class_requires_media_type"
                )
            object.__setattr__(
                self,
                "storage_class",
                storage_class_for_media_type(self.expected_media_type),
            )
        for field_name, value in (
            ("work_uri", self.work_uri),
            ("expression_uri", self.expression_uri),
            ("manifestation_uri", self.manifestation_uri),
            ("exemplar_uri", self.exemplar_uri),
            ("archive_locator", self.archive_locator),
            ("accept", self.accept),
            ("storage_class", self.storage_class),
        ):
            if type(value) is not str or not value.strip() or value != value.strip():
                raise CHSourceContractError(f"ch_acquisition.required_text:{field_name}")


class CHAcquisitionStatus(StrEnum):
    STORED = "stored"
    ALREADY_PRESENT = "already_present"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CHAcquisitionDiagnostic:
    rule_id: str
    phase: str
    family: str
    reason: str
    locator: str
    url: str
    status_code: int
    blocking: bool
    strict_disposition: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("rule_id", self.rule_id),
            ("phase", self.phase),
            ("family", self.family),
            ("reason", self.reason),
            ("locator", self.locator),
            ("url", self.url),
            ("strict_disposition", self.strict_disposition),
        ):
            if type(value) is not str or not value.strip() or value != value.strip():
                raise CHSourceContractError(f"ch_acquisition.diagnostic_text:{field_name}")
        if type(self.status_code) is not int:
            raise CHSourceContractError("ch_acquisition.diagnostic_status_code_type")
        if type(self.blocking) is not bool:
            raise CHSourceContractError("ch_acquisition.diagnostic_blocking_type")
        if self.blocking and self.strict_disposition not in {"block", "reject", "fail"}:
            raise CHSourceContractError("ch_acquisition.diagnostic_not_strict")

    def to_jsonable(self) -> dict[str, str | int | bool]:
        return {
            "rule_id": self.rule_id,
            "phase": self.phase,
            "family": self.family,
            "reason": self.reason,
            "locator": self.locator,
            "url": self.url,
            "status_code": self.status_code,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
        }


@dataclass(frozen=True, slots=True)
class CHArtifactAcquisitionResult:
    request: CHArtifactAcquisitionRequest
    status: CHAcquisitionStatus
    artifact: CHArtifactWitness | None
    diagnostic: CHAcquisitionDiagnostic | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CHAcquisitionStatus):
            raise CHSourceContractError("ch_acquisition.status_must_be_typed")
        if self.status not in {
            CHAcquisitionStatus.STORED,
            CHAcquisitionStatus.ALREADY_PRESENT,
            CHAcquisitionStatus.FAILED,
        }:
            raise CHSourceContractError("ch_acquisition.unknown_status")
        if self.status == CHAcquisitionStatus.FAILED:
            if self.artifact is not None or self.diagnostic is None:
                raise CHSourceContractError("ch_acquisition.failed_result_missing_diagnostic")
        elif self.artifact is None or self.diagnostic is not None:
            raise CHSourceContractError("ch_acquisition.success_result_shape")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.artifact_acquisition_result.v0",
            "status": self.status,
            "request": {
                "exemplar_uri": self.request.exemplar_uri,
                "archive_locator": self.request.archive_locator,
                "language": self.request.language.value,
                "artifact_role": self.request.artifact_role.value,
                "storage_class": self.request.storage_class,
            },
            "artifact": self.artifact.to_jsonable() if self.artifact else None,
            "diagnostic": self.diagnostic.to_jsonable() if self.diagnostic else None,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _sha256(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _failed(
    request: CHArtifactAcquisitionRequest,
    *,
    rule_id: str,
    reason: str,
    status_code: int,
    blocking: bool = True,
) -> CHArtifactAcquisitionResult:
    diagnostic = CHAcquisitionDiagnostic(
        rule_id=rule_id,
        phase="acquisition",
        family="source_pathology",
        reason=reason,
        locator=request.archive_locator,
        url=request.exemplar_uri,
        status_code=status_code,
        blocking=blocking,
        strict_disposition="block" if blocking else "record",
    )
    return CHArtifactAcquisitionResult(request, CHAcquisitionStatus.FAILED, None, diagnostic)


def acquire_artifact(
    archive: CHArchiveWriter,
    request: CHArtifactAcquisitionRequest,
    *,
    transport: CHTransport | None = None,
    timeout_s: float = 60.0,
    retrieved_at: str | None = None,
) -> CHArtifactAcquisitionResult:
    """Fetch, verify, and archive one exact Fedlex exemplar.

    Existing identical bytes are a cache hit.  Existing different bytes at the
    same archive locator are a blocking source-revision conflict; they are not
    overwritten.
    """

    client = transport or UrllibCHTransport()
    response = client.get(request.exemplar_uri, accept=request.accept, timeout_s=timeout_s)
    if response.status_code < 200 or response.status_code >= 300:
        reason = response.transport_error or f"HTTP status {response.status_code}"
        return _failed(
            request,
            rule_id="ch_missing_public_xml" if response.status_code == 404 else "ch_acquisition_http_error",
            reason=reason,
            status_code=response.status_code,
        )

    media_type = response.content_type or response.header("Content-Type") or request.expected_media_type
    if not media_type:
        return _failed(
            request,
            rule_id="ch_manifestation_media_type_missing",
            reason="successful response has no content type witness",
            status_code=response.status_code,
        )
    if request.expected_media_type:
        observed_media_type = media_type.split(";", 1)[0].strip().lower()
        expected_media_type = request.expected_media_type.split(";", 1)[0].strip().lower()
        if observed_media_type != expected_media_type:
            return _failed(
                request,
                rule_id="ch_manifestation_media_type_mismatch",
                reason=(
                    f"expected {request.expected_media_type!r}, "
                    f"received {media_type!r}"
                ),
                status_code=response.status_code,
            )
    observed_dt = datetime.now(UTC)
    observed = retrieved_at or observed_dt.isoformat()
    witness = CHArtifactWitness(
        work_uri=request.work_uri,
        expression_uri=request.expression_uri,
        manifestation_uri=request.manifestation_uri,
        exemplar_uri=request.exemplar_uri,
        exemplar_relation=request.exemplar_relation,
        language=request.language,
        media_type=media_type,
        source_role=request.source_role,
        artifact_role=request.artifact_role,
        retrieved_at=observed,
        archive_locator=request.archive_locator,
        sha256=_sha256(response.body),
        byte_length=len(response.body),
    )
    existing = archive.get(request.archive_locator)
    if existing is not None:
        if existing != response.body:
            return _failed(
                request,
                rule_id="ch_manifestation_revision_ambiguous",
                reason="archive locator already contains different bytes; refusing overwrite",
                status_code=response.status_code,
            )
        return CHArtifactAcquisitionResult(request, CHAcquisitionStatus.ALREADY_PRESENT, witness)

    archive.store(
        request.archive_locator,
        response.body,
        observed_at=observed_dt,
        storage_class=request.storage_class,
        metadata={
            "source_uri": request.exemplar_uri,
            "sha256": witness.sha256,
            "language": request.language.value,
            "artifact_role": request.artifact_role.value,
        },
    )
    return CHArtifactAcquisitionResult(request, CHAcquisitionStatus.STORED, witness)


def build_sparql_url(query: str, *, endpoint: str = FEDLEX_SPARQL_ENDPOINT) -> str:
    if type(query) is not str or not query.strip():
        raise CHSourceContractError("ch_acquisition.empty_sparql_query")
    if type(endpoint) is not str or not endpoint.startswith("https://"):
        raise CHSourceContractError("ch_acquisition.invalid_sparql_endpoint")
    return f"{endpoint}?{urlencode({'query': query, 'format': 'application/sparql-results+json'})}"


def fetch_sparql_snapshot(
    query: str,
    *,
    transport: CHTransport | None = None,
    endpoint: str = FEDLEX_SPARQL_ENDPOINT,
    timeout_s: float = 60.0,
) -> CHHttpResponse:
    """Acquire one raw SPARQL response; parsing belongs to the inventory phase."""

    url = build_sparql_url(query, endpoint=endpoint)
    return (transport or UrllibCHTransport()).get(
        url,
        accept="application/sparql-results+json",
        timeout_s=timeout_s,
    )


def archive_sparql_snapshot(
    archive: CHArchiveWriter,
    *,
    locator: str,
    query: str,
    response: CHHttpResponse,
) -> str:
    """Store one raw graph response without interpreting its rows.

    The archive locator is immutable: a different response at the same locator
    is a source-revision conflict and must be handled by a new locator/epoch.
    """

    if type(locator) is not str or not locator.strip():
        raise CHSourceContractError("ch_acquisition.empty_sparql_archive_locator")
    if type(query) is not str or not query.strip():
        raise CHSourceContractError("ch_acquisition.empty_sparql_query")
    if not isinstance(response, CHHttpResponse):
        raise TypeError("archive_sparql_snapshot.response must be CHHttpResponse")
    existing = archive.get(locator)
    if existing is not None and existing != response.body:
        raise CHSourceContractError("ch_acquisition.sparql_locator_byte_conflict")
    if existing is None:
        archive.store(
            locator,
            response.body,
            observed_at=datetime.now(UTC),
            storage_class=CHStorageClass.JSON.value,
            metadata={
                "query": query,
                "query_sha256": _sha256(query.encode("utf-8")),
                "status_code": str(response.status_code),
                "content_type": response.content_type,
                "transport_error": response.transport_error,
            },
        )
    return _sha256(response.body)


def resolve_ch_farchive_path() -> tuple[Path, str]:
    return resolve_farchive_path(CH_FARCHIVE_NAME, explicit_env=CH_FARCHIVE_ENV)


def open_ch_farchive(
    db_path: Path | None = None,
    *,
    readonly: bool = True,
    allow_create: bool = False,
) -> "Farchive":
    """Open the Swiss archive; only explicit ingest may create it."""

    from farchive import Farchive

    if allow_create and readonly:
        raise CHSourceContractError("ch_acquisition.allow_create_requires_writable")
    if not readonly and not allow_create:
        raise CHSourceContractError("ch_acquisition.writable_requires_allow_create")
    if db_path is None:
        path, _rule = resolve_ch_farchive_path()
        explicit_env: str | None = CH_FARCHIVE_ENV
    else:
        path = Path(db_path)
        explicit_env = None
    if allow_create:
        validate_farchive_create_path(path, explicit_env=explicit_env)
        path.parent.mkdir(parents=True, exist_ok=True)
        return Farchive(path, readonly=False)
    return Farchive(path, readonly=readonly)


__all__ = [
    "CHArtifactAcquisitionRequest",
    "CHArtifactAcquisitionResult",
    "CHAcquisitionDiagnostic",
    "CHAcquisitionStatus",
    "CHArchiveWriter",
    "CHHttpResponse",
    "CHStorageClass",
    "CHTransport",
    "UrllibCHTransport",
    "acquire_artifact",
    "archive_sparql_snapshot",
    "build_sparql_url",
    "fetch_sparql_snapshot",
    "open_ch_farchive",
    "resolve_ch_farchive_path",
    "storage_class_for_media_type",
]
