"""Immutable Polish response observations backed by ``Farchive``.

An HTTP response is an observation, not a mutable cache entry.  If a keeper
serves different bytes behind one locator, the new observation receives a new
identity and points back to the prior observation.  Failed and optional lanes
remain rows so acquisition cannot become a silent filter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from typing import cast
from collections.abc import Mapping

from lawvm.core.frozen_values import freeze_mapping
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.poland.eli_api import PLApiResourceKind, PLResourceRequest
from lawvm.poland.identifiers import PLPublicationRef, PLSourceManifestationKind
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash


POLAND_RESPONSE_SCHEMA = "lawvm.poland.response_observation.v1"


class PLObservationStatus(StrEnum):
    """Terminal disposition of one requested response."""

    FETCHED = "fetched"
    NOT_FOUND = "not_found"
    HTTP_ERROR = "http_error"
    TRANSPORT_ERROR = "transport_error"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class PLResponseObservation:
    """One immutable response/failure row in the acquisition account."""

    request_id: str
    locator: str
    resource_kind: PLApiResourceKind
    source_kind: PLSourceManifestationKind
    publication: PLPublicationRef | None
    media_type: str
    observed_at: str
    status: PLObservationStatus
    http_status: int | None = None
    payload_sha256: str = ""
    byte_count: int = 0
    etag: str = ""
    last_modified: str = ""
    failure_reason: str = ""
    bounded_preview: str = ""
    supersedes_observation_id: str | None = None
    cache_hit: bool = False
    headers: Mapping[str, str] = field(default_factory=dict)
    schema: str = field(default=POLAND_RESPONSE_SCHEMA)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("request_id", self.request_id),
            ("locator", self.locator),
            ("media_type", self.media_type),
            ("observed_at", self.observed_at),
        ):
            if not value:
                raise ValueError(f"PLResponseObservation.{field_name} is required")
        if self.byte_count < 0:
            raise ValueError("PLResponseObservation.byte_count must be non-negative")
        if self.status is PLObservationStatus.FETCHED and not self.payload_sha256:
            raise ValueError("fetched observations require payload_sha256")
        if self.status is not PLObservationStatus.FETCHED and self.payload_sha256:
            raise ValueError("failed observations cannot carry a payload digest")
        if len(self.failure_reason) > 400 or len(self.bounded_preview) > 400:
            object.__setattr__(self, "failure_reason", self.failure_reason[:400])
            object.__setattr__(self, "bounded_preview", self.bounded_preview[:400])
        object.__setattr__(self, "headers", cast(Mapping[str, str], freeze_mapping(self.headers)))

    @property
    def observation_id(self) -> str:
        return leaf_hash("pl_response_observation", self._identity_body())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "request_id": self.request_id,
            "locator": self.locator,
            "resource_kind": self.resource_kind.value,
            "source_kind": self.source_kind.value,
            "publication": self.publication.to_jsonable() if self.publication is not None else None,
            "media_type": self.media_type,
            "observed_at": self.observed_at,
            "status": self.status.value,
            "http_status": self.http_status,
            "payload_sha256": self.payload_sha256,
            "byte_count": self.byte_count,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "failure_reason": self.failure_reason,
            "bounded_preview": self.bounded_preview,
            "supersedes_observation_id": self.supersedes_observation_id,
            "cache_hit": self.cache_hit,
            "headers": dict(self.headers),
        }

    @classmethod
    def fetched(
        cls,
        request: PLResourceRequest,
        payload: bytes,
        *,
        observed_at: str,
        http_status: int = 200,
        headers: Mapping[str, str] | None = None,
        supersedes_observation_id: str | None = None,
        cache_hit: bool = False,
    ) -> "PLResponseObservation":
        if type(payload) is not bytes:
            raise TypeError("PLResponseObservation.fetched payload must be bytes")
        return cls(
            request_id=request.request_id,
            locator=request.locator,
            resource_kind=request.kind,
            source_kind=request.source_kind,
            publication=request.publication,
            media_type=request.media_type,
            observed_at=observed_at,
            status=PLObservationStatus.FETCHED,
            http_status=http_status,
            payload_sha256=sha256(payload).hexdigest(),
            byte_count=len(payload),
            etag=(headers or {}).get("etag", ""),
            last_modified=(headers or {}).get("last-modified", ""),
            bounded_preview=payload[:400].decode("utf-8", errors="replace"),
            supersedes_observation_id=supersedes_observation_id,
            cache_hit=cache_hit,
            headers=headers or {},
        )

    @classmethod
    def failed(
        cls,
        request: PLResourceRequest,
        *,
        observed_at: str,
        status: PLObservationStatus,
        reason: str,
        http_status: int | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> "PLResponseObservation":
        if status is PLObservationStatus.FETCHED:
            raise ValueError("failed observation status cannot be fetched")
        return cls(
            request_id=request.request_id,
            locator=request.locator,
            resource_kind=request.kind,
            source_kind=request.source_kind,
            publication=request.publication,
            media_type=request.media_type,
            observed_at=observed_at,
            status=status,
            http_status=http_status,
            failure_reason=reason[:400],
            headers=headers or {},
        )

    def source_witness(self) -> SourceWitness:
        digest = (
            DigestWitness(digest_algorithm="sha256", digest=self.payload_sha256)
            if self.payload_sha256
            else None
        )
        return SourceWitness(
            source_role=self.source_kind.value,
            artifact_id=self.observation_id,
            source_unit_id=self.request_id,
            locator=self.locator,
            version_id=self.observed_at,
            digest=digest,
            bounded_preview=self.bounded_preview,
            source_lane="poland_eli_acquisition",
            metadata={
                "status": self.status.value,
                "resource_kind": self.resource_kind.value,
                "http_status": self.http_status,
                "replay_authorized": False,
            },
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        body = self._identity_body()
        body["observation_id"] = self.observation_id
        body["replay_authorized"] = False
        return body


__all__ = [
    "PLObservationStatus",
    "PLResponseObservation",
    "POLAND_RESPONSE_SCHEMA",
]
