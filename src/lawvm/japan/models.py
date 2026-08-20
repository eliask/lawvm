"""Typed source and acquisition carriers for the Japanese Law frontend.

This module deliberately stops at the source/PIT waist.  The e-Gov JSON
payloads are handled at the HTTP boundary, then immediately become frozen
typed carriers; no JSON field is allowed to act as replay authority.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from typing import cast
from collections.abc import Mapping
from urllib.parse import quote

JAPAN_FARCHIVE_NAME = "japan.farchive"
EGOV_API_BASE = "https://laws.e-gov.go.jp/api/2"
EGOV_BULK_XML_URL = (
    "https://laws.e-gov.go.jp/bulkdownload?file_section=1&only_xml_flag=true"
)
_REVISION_ID_RE = re.compile(
    r"^(?P<law_id>[^_]+)_(?P<effective_date>\d{8})_(?P<amendment_law_id>[^_]+)$"
)


class JapanApiPayloadError(ValueError):
    """An e-Gov response did not satisfy the documented source schema."""

    def __init__(self, *, endpoint: str, reason: str, payload_excerpt: str) -> None:
        self.endpoint = endpoint
        self.reason = reason
        self.payload_excerpt = payload_excerpt[:400]
        super().__init__(
            f"JAPAN_API_PAYLOAD_UNRESOLVED: {reason}; endpoint={endpoint}; "
            f"payload={self.payload_excerpt!r}"
        )


class JapanRevisionIdError(ValueError):
    """A revision identifier could not be parsed without guessing."""

    def __init__(self, *, revision_id: str, reason: str) -> None:
        self.revision_id = revision_id
        self.reason = reason
        super().__init__(
            f"JAPAN_REVISION_ID_UNRESOLVED: {reason}; revision_id={revision_id!r}"
        )


class JapanNetworkError(RuntimeError):
    """A named acquisition failure retained by the acquisition report."""

    def __init__(
        self,
        *,
        url: str,
        reason: str,
        detail: str = "",
        status_code: int | None = None,
        content_type: str = "",
        body_digest: str = "",
        body_preview: str = "",
        attempt: int = 1,
        headers: tuple[tuple[str, str], ...] = (),
        elapsed_seconds: float | None = None,
        incident_id: str = "",
    ) -> None:
        self.url = url
        self.reason = reason
        self.detail = detail[:400]
        self.status_code = status_code
        self.content_type = content_type[:200]
        self.body_digest = body_digest
        self.body_preview = body_preview[:400]
        self.attempt = attempt
        self.headers = tuple(headers)
        self.elapsed_seconds = elapsed_seconds
        self.incident_id = incident_id
        super().__init__(
            f"JAPAN_SOURCE_FETCH_FAILED: {reason}; url={url}; detail={self.detail!r}"
        )


@dataclass(frozen=True, slots=True)
class JPRevisionId:
    """The lossless parsed form of an e-Gov ``law_revision_id``."""

    raw: str
    law_id: str
    effective_date: date
    amendment_law_id: str

    @property
    def is_baseline(self) -> bool:
        return self.amendment_law_id == "000000000000000"

    @classmethod
    def parse(cls, raw: str) -> "JPRevisionId":
        match = _REVISION_ID_RE.fullmatch(raw.strip())
        if match is None:
            raise JapanRevisionIdError(
                revision_id=raw,
                reason="expected law_id_YYYYMMDD_amending_law_id",
            )
        date_text = match.group("effective_date")
        try:
            effective_date = date(
                int(date_text[:4]), int(date_text[4:6]), int(date_text[6:8])
            )
        except ValueError as exc:
            raise JapanRevisionIdError(
                revision_id=raw,
                reason=f"effective-date component is invalid: {date_text}",
            ) from exc
        return cls(
            raw=raw,
            law_id=match.group("law_id"),
            effective_date=effective_date,
            amendment_law_id=match.group("amendment_law_id"),
        )


@dataclass(frozen=True, slots=True)
class JPLawIdentity:
    """Law-level identity from the e-Gov law list."""

    law_id: str
    law_num: str
    law_type: str
    promulgation_date: str | None
    title: str
    current_revision_id: str

    @property
    def work_identity(self) -> "JPWorkIdentity":
        """Return the intrinsic identity used by transition/source ledgers."""
        return JPWorkIdentity(
            canonical_id=f"jp:egov:{self.law_id}",
            work_kind=self.law_type,
            source_id=self.law_id,
        )

    @classmethod
    def from_payload(
        cls, payload: Mapping[str, object], *, endpoint: str
    ) -> "JPLawIdentity":
        law_info = _mapping(payload, "law_info", endpoint=endpoint)
        revision_info = _mapping(payload, "current_revision_info", endpoint=endpoint)
        law_id = _required_str(law_info, "law_id", endpoint=endpoint)
        current_revision_id = _required_str(
            revision_info, "law_revision_id", endpoint=endpoint
        )
        parsed_revision = JPRevisionId.parse(current_revision_id)
        if parsed_revision.law_id != law_id:
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason=(
                    "current_revision_info.law_revision_id belongs to a different "
                    f"law ({parsed_revision.law_id!r} != {law_id!r})"
                ),
                payload_excerpt=_payload_excerpt(payload),
            )
        return cls(
            law_id=law_id,
            law_num=_required_str(law_info, "law_num", endpoint=endpoint),
            law_type=_required_str(law_info, "law_type", endpoint=endpoint),
            promulgation_date=_optional_str(
                law_info, "promulgation_date", endpoint=endpoint
            ),
            title=_required_str(revision_info, "law_title", endpoint=endpoint),
            current_revision_id=current_revision_id,
        )


@dataclass(frozen=True, slots=True)
class JPRevisionRecord:
    """One revision-history row, retaining temporal metadata as evidence."""

    revision_id: JPRevisionId
    law_type: str
    title: str
    updated: str | None
    amendment_promulgate_date: str | None
    amendment_enforcement_date: str | None
    amendment_enforcement_comment: str | None
    amendment_scheduled_enforcement_date: str | None
    amendment_law_id: str | None
    amendment_law_num: str | None
    amendment_law_title: str | None
    amendment_type: str | None
    mission: str | None
    repeal_status: str | None
    repeal_date: str | None
    remain_in_force: bool | None
    current_revision_status: str | None

    @classmethod
    def from_payload(
        cls, payload: Mapping[str, object], *, endpoint: str
    ) -> "JPRevisionRecord":
        raw_id = _required_str(payload, "law_revision_id", endpoint=endpoint)
        revision_id = JPRevisionId.parse(raw_id)
        raw_amendment_id = _optional_str(
            payload, "amendment_law_id", endpoint=endpoint
        )
        if raw_amendment_id and raw_amendment_id != revision_id.amendment_law_id:
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason=(
                    "amendment_law_id disagrees with the revision-id component "
                    f"({raw_amendment_id!r} != {revision_id.amendment_law_id!r})"
                ),
                payload_excerpt=_payload_excerpt(payload),
            )
        return cls(
            revision_id=revision_id,
            law_type=_required_str(payload, "law_type", endpoint=endpoint),
            title=_required_str(payload, "law_title", endpoint=endpoint),
            updated=_optional_str(payload, "updated", endpoint=endpoint),
            amendment_promulgate_date=_optional_str(
                payload, "amendment_promulgate_date", endpoint=endpoint
            ),
            amendment_enforcement_date=_optional_str(
                payload, "amendment_enforcement_date", endpoint=endpoint
            ),
            amendment_enforcement_comment=_optional_str(
                payload, "amendment_enforcement_comment", endpoint=endpoint
            ),
            amendment_scheduled_enforcement_date=_optional_str(
                payload, "amendment_scheduled_enforcement_date", endpoint=endpoint
            ),
            amendment_law_id=raw_amendment_id,
            amendment_law_num=_optional_str(
                payload, "amendment_law_num", endpoint=endpoint
            ),
            amendment_law_title=_optional_str(
                payload, "amendment_law_title", endpoint=endpoint
            ),
            amendment_type=_optional_str(
                payload, "amendment_type", endpoint=endpoint
            ),
            mission=_optional_str(payload, "mission", endpoint=endpoint),
            repeal_status=_optional_str(
                payload, "repeal_status", endpoint=endpoint
            ),
            repeal_date=_optional_str(payload, "repeal_date", endpoint=endpoint),
            remain_in_force=_optional_bool(
                payload, "remain_in_force", endpoint=endpoint
            ),
            current_revision_status=_optional_str(
                payload, "current_revision_status", endpoint=endpoint
            ),
        )

    def archive_metadata(self) -> dict[str, object]:
        """Metadata projection stored next to the immutable XML bytes."""
        return {
            "law_id": self.revision_id.law_id,
            "law_revision_id": self.revision_id.raw,
            "effective_date": self.revision_id.effective_date.isoformat(),
            "amendment_law_id": self.amendment_law_id,
            "law_type": self.law_type,
            "law_title": self.title,
            "updated": self.updated,
            "amendment_promulgate_date": self.amendment_promulgate_date,
            "amendment_enforcement_date": self.amendment_enforcement_date,
            "amendment_enforcement_comment": self.amendment_enforcement_comment,
            "amendment_scheduled_enforcement_date": (
                self.amendment_scheduled_enforcement_date
            ),
            "amendment_law_num": self.amendment_law_num,
            "amendment_law_title": self.amendment_law_title,
            "amendment_type": self.amendment_type,
            "mission": self.mission,
            "repeal_status": self.repeal_status,
            "repeal_date": self.repeal_date,
            "remain_in_force": self.remain_in_force,
            "current_revision_status": self.current_revision_status,
        }


@dataclass(frozen=True, slots=True)
class JPLawPage:
    """One page of the paginated ``/laws`` response."""

    offset: int
    limit: int
    total_count: int
    next_offset: int | None
    laws: tuple[JPLawIdentity, ...]


@dataclass(frozen=True, slots=True)
class JPLawHistory:
    """A law and its complete revision list."""

    law: JPLawIdentity
    revisions: tuple[JPRevisionRecord, ...]


@dataclass(frozen=True, slots=True)
class JPAttachedFile:
    """One publisher-declared attachment in an e-Gov ``law_data`` response."""

    revision_id: JPRevisionId
    src: str
    updated: str | None

    def __post_init__(self) -> None:
        if not self.src.strip():
            raise ValueError("JPAttachedFile.src must be non-empty")

    @property
    def member_name(self) -> str:
        """Return the source path in the publisher's ZIP namespace."""
        return self.src.removeprefix("./").lstrip("/")

    def as_dict(self) -> dict[str, object]:
        return {
            "law_revision_id": self.revision_id.raw,
            "src": self.src,
            "member_name": self.member_name,
            "updated": self.updated,
        }


@dataclass(frozen=True, slots=True)
class JPLawData:
    """Typed e-Gov law-data envelope used for attachment expectations.

    The full ``law_full_text`` payload remains stored as immutable source JSON
    by the acquisition lane.  This carrier owns only the metadata needed to
    reconcile publisher-declared attachment membership; it never authorizes a
    replay operation.
    """

    law: JPLawIdentity
    revision: JPRevisionRecord
    attached_files: tuple[JPAttachedFile, ...]
    attached_files_info_present: bool

    @classmethod
    def from_payload(
        cls, payload: Mapping[str, object], *, endpoint: str
    ) -> "JPLawData":
        law_info = _mapping(payload, "law_info", endpoint=endpoint)
        revision_info = _mapping(payload, "revision_info", endpoint=endpoint)
        law_id = _required_str(law_info, "law_id", endpoint=endpoint)
        raw_revision_id = _required_str(
            revision_info, "law_revision_id", endpoint=endpoint
        )
        revision_id = JPRevisionId.parse(raw_revision_id)
        if revision_id.law_id != law_id:
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason=(
                    "law_data law_info.law_id disagrees with revision_info: "
                    f"{law_id!r} != {revision_id.law_id!r}"
                ),
                payload_excerpt=_payload_excerpt(payload),
            )
        revision = JPRevisionRecord.from_payload(revision_info, endpoint=endpoint)
        if revision.revision_id != revision_id:
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason="law_data revision carrier was not parsed consistently",
                payload_excerpt=_payload_excerpt(payload),
            )
        raw_info = payload.get("attached_files_info")
        if raw_info is None:
            return cls(
                law=_law_identity_from_data(law_info, revision),
                revision=revision,
                attached_files=(),
                attached_files_info_present=False,
            )
        if not isinstance(raw_info, Mapping):
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason="attached_files_info must be an object or null",
                payload_excerpt=_payload_excerpt(payload),
            )
        raw_files = cast(Mapping[str, object], raw_info).get("attached_files")
        if raw_files is None:
            raw_files = []
        if not isinstance(raw_files, list):
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason="attached_files_info.attached_files must be an array",
                payload_excerpt=_payload_excerpt(payload),
            )
        files: list[JPAttachedFile] = []
        seen: set[str] = set()
        for index, item in enumerate(raw_files):
            if not isinstance(item, Mapping):
                raise JapanApiPayloadError(
                    endpoint=endpoint,
                    reason=f"attached_files[{index}] must be an object",
                    payload_excerpt=_payload_excerpt(payload),
                )
            item_mapping = cast(Mapping[str, object], item)
            item_revision = JPRevisionId.parse(
                _required_str(item_mapping, "law_revision_id", endpoint=endpoint)
            )
            if item_revision != revision_id:
                raise JapanApiPayloadError(
                    endpoint=endpoint,
                    reason=(
                        f"attached_files[{index}] belongs to {item_revision.raw!r}, "
                        f"not {revision_id.raw!r}"
                    ),
                    payload_excerpt=_payload_excerpt(payload),
                )
            src = _required_str(item_mapping, "src", endpoint=endpoint)
            if src in seen:
                raise JapanApiPayloadError(
                    endpoint=endpoint,
                    reason=f"attached_files contains duplicate src {src!r}",
                    payload_excerpt=_payload_excerpt(payload),
                )
            seen.add(src)
            files.append(
                JPAttachedFile(
                    revision_id=revision_id,
                    src=src,
                    updated=_optional_str(item_mapping, "updated", endpoint=endpoint),
                )
            )
        return cls(
            law=_law_identity_from_data(law_info, revision),
            revision=revision,
            attached_files=tuple(files),
            attached_files_info_present=True,
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "law": self.law.work_identity.as_dict(),
            "revision": self.revision.archive_metadata(),
            "attached_files_info_present": self.attached_files_info_present,
            "attached_files": [item.as_dict() for item in self.attached_files],
        }


def _law_identity_from_data(
    law_info: Mapping[str, object], revision: JPRevisionRecord
) -> JPLawIdentity:
    """Build the law identity from the law-data response's two typed blocks."""

    return JPLawIdentity(
        law_id=revision.revision_id.law_id,
        law_num=_required_str(law_info, "law_num", endpoint="law_data"),
        law_type=revision.law_type,
        promulgation_date=_optional_str(
            law_info, "promulgation_date", endpoint="law_data"
        ),
        title=revision.title,
        current_revision_id=revision.revision_id.raw,
    )


@dataclass(frozen=True, slots=True)
class JPWorkIdentity:
    """Stable work identity independent of display title or row position."""

    canonical_id: str
    work_kind: str
    source_id: str

    def __post_init__(self) -> None:
        for name in ("canonical_id", "work_kind", "source_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPWorkIdentity.{name} must be non-empty text")

    def as_dict(self) -> dict[str, str]:
        return {
            "canonical_id": self.canonical_id,
            "work_kind": self.work_kind,
            "source_id": self.source_id,
        }


@dataclass(frozen=True, slots=True)
class JPWorkAlias:
    """One provider alias retained as crosswalk evidence."""

    provider: str
    value: str
    locator: str
    relation: str = "alias"

    def __post_init__(self) -> None:
        for name in ("provider", "value", "locator", "relation"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPWorkAlias.{name} must be non-empty text")

    def as_dict(self) -> dict[str, str]:
        return {
            "provider": self.provider,
            "value": self.value,
            "locator": self.locator,
            "relation": self.relation,
        }


@dataclass(frozen=True, slots=True)
class JPWorkCrosswalk:
    """A non-merging identity crosswalk with explicit conflict status."""

    canonical: JPWorkIdentity
    aliases: tuple[JPWorkAlias, ...] = ()
    status: str = "incomplete"
    findings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.canonical, JPWorkIdentity):
            raise TypeError("JPWorkCrosswalk.canonical must be JPWorkIdentity")
        object.__setattr__(self, "aliases", tuple(self.aliases))
        object.__setattr__(self, "findings", tuple(self.findings))
        if not all(isinstance(item, JPWorkAlias) for item in self.aliases):
            raise TypeError("JPWorkCrosswalk.aliases must contain JPWorkAlias")
        if self.status not in {"consistent", "conflict", "incomplete"}:
            raise ValueError("JPWorkCrosswalk.status is invalid")

    def as_dict(self) -> dict[str, object]:
        return {
            "canonical": self.canonical.as_dict(),
            "aliases": [item.as_dict() for item in self.aliases],
            "status": self.status,
            "findings": list(self.findings),
        }


@dataclass(frozen=True, slots=True)
class JPFetchFailure:
    """A durable, typed acquisition residual."""

    phase: str
    url: str
    locator: str
    rule_id: str
    reason: str
    detail: str
    status_code: int | None = None
    content_type: str = ""
    body_digest: str = ""
    body_preview: str = ""
    attempt: int = 1
    disposition: str = "terminal"
    headers: tuple[tuple[str, str], ...] = ()
    delay_seconds: float | None = None
    incident_id: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "phase": self.phase,
            "url": self.url,
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "detail": self.detail,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "body_digest": self.body_digest,
            "body_preview": self.body_preview,
            "attempt": self.attempt,
            "disposition": self.disposition,
            "headers": [list(item) for item in self.headers],
            "delay_seconds": self.delay_seconds,
            "incident_id": self.incident_id,
        }


@dataclass(frozen=True, slots=True)
class JPFetchAttempt:
    """One explicit acquisition identifier/response rung.

    The attempt is deliberately separate from :class:`JPFetchFailure`: a
    successful fallback has useful response evidence too, and a terminal
    failure may contain several identifier forms.  It is source-plane
    accounting only; it never grants a checkpoint or replay operation.
    """

    phase: str
    identifier_form: str
    identifier: str
    url: str
    attempt: int
    status_code: int | None
    content_type: str
    body_digest: str
    body_preview: str
    disposition: str
    headers: tuple[tuple[str, str], ...] = ()
    delay_seconds: float | None = None
    incident_id: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "phase": self.phase,
            "identifier_form": self.identifier_form,
            "identifier": self.identifier,
            "url": self.url,
            "attempt": self.attempt,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "body_digest": self.body_digest,
            "body_preview": self.body_preview,
            "disposition": self.disposition,
            "headers": [list(item) for item in self.headers],
            "delay_seconds": self.delay_seconds,
            "incident_id": self.incident_id,
        }


def content_digest(data: bytes) -> str:
    """Return the immutable SHA-256 source witness for archived bytes."""
    return hashlib.sha256(data).hexdigest()


def response_incident_id(
    *,
    status_code: int | None,
    content_type: str,
    body_digest: str,
    body_preview: str,
) -> str:
    """Return a stable, bounded ID for one repeatable publisher incident.

    The ID deliberately excludes the law identifier and URL.  A homogeneous
    endpoint failure can therefore trip a circuit breaker while every law
    still receives its own attempt and failure receipt.
    """
    material = json.dumps(
        {
            "status_code": status_code,
            "content_type": content_type[:200].lower(),
            "body_digest": body_digest,
            "body_preview": body_preview[:400],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "jp-incident:" + hashlib.sha256(material).hexdigest()[:24]


def law_history_locator(law_id: str) -> str:
    return f"jp://law/{law_id}/history.json"


def revision_xml_locator(revision_id: JPRevisionId) -> str:
    return f"jp://law/{revision_id.law_id}/revision/{revision_id.raw}.xml"


def revision_attachment_locator(revision_id: JPRevisionId) -> str:
    """Canonical locator for the revision's e-Gov attachment ZIP."""
    return f"jp://law/{revision_id.law_id}/revision/{revision_id.raw}/attachments.zip"


def law_data_locator(revision_id: JPRevisionId) -> str:
    """Canonical locator for an archived e-Gov ``law_data`` response."""
    return f"jp://law/{revision_id.law_id}/revision/{revision_id.raw}/data.json"


def catalog_page_locator(offset: int, limit: int) -> str:
    return f"jp://api/laws?offset={offset}&limit={limit}"


def history_url(law_id: str, *, base_url: str = EGOV_API_BASE) -> str:
    return f"{base_url.rstrip('/')}/law_revisions/{quote(law_id, safe='')}"


def revision_xml_url(revision_id: JPRevisionId, *, base_url: str = EGOV_API_BASE) -> str:
    return f"{base_url.rstrip('/')}/law_file/xml/{revision_id.raw}"


def revision_attachment_url(
    revision_id: JPRevisionId, *, base_url: str = EGOV_API_BASE
) -> str:
    return f"{base_url.rstrip('/')}/attachment/{revision_id.raw}"


def law_data_url(identifier: str, *, base_url: str = EGOV_API_BASE) -> str:
    """Return the official law-data endpoint for a law/revision identifier."""
    return f"{base_url.rstrip('/')}/law_data/{quote(identifier, safe='')}"


def parse_law_page(
    raw: bytes, *, endpoint: str, offset: int, limit: int
) -> JPLawPage:
    payload = _json_mapping(raw, endpoint=endpoint)
    total_count = _required_int(payload, "total_count", endpoint=endpoint)
    next_offset = _optional_int(payload, "next_offset", endpoint=endpoint)
    raw_laws = payload.get("laws")
    if not isinstance(raw_laws, list):
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason="laws must be an array",
            payload_excerpt=_payload_excerpt(payload),
        )
    law_payloads: list[Mapping[str, object]] = []
    for item in raw_laws:
        if isinstance(item, Mapping):
            law_payloads.append(cast(Mapping[str, object], item))
    laws = tuple(
        JPLawIdentity.from_payload(item, endpoint=endpoint) for item in law_payloads
    )
    if len(laws) != len(raw_laws):
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason="laws contained a non-object item",
            payload_excerpt=_payload_excerpt(payload),
        )
    return JPLawPage(
        offset=offset,
        limit=limit,
        total_count=total_count,
        next_offset=next_offset,
        laws=laws,
    )


def parse_law_history(raw: bytes, *, endpoint: str) -> JPLawHistory:
    payload = _json_mapping(raw, endpoint=endpoint)
    law_info = _mapping(payload, "law_info", endpoint=endpoint)
    law_id = _required_str(law_info, "law_id", endpoint=endpoint)
    law_num = _required_str(law_info, "law_num", endpoint=endpoint)
    law_type = _required_str(law_info, "law_type", endpoint=endpoint)
    raw_revisions = payload.get("revisions")
    if not isinstance(raw_revisions, list):
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason="revisions must be an array",
            payload_excerpt=_payload_excerpt(payload),
        )
    revision_payloads: list[Mapping[str, object]] = []
    for item in raw_revisions:
        if isinstance(item, Mapping):
            revision_payloads.append(cast(Mapping[str, object], item))
    revisions = tuple(
        JPRevisionRecord.from_payload(item, endpoint=endpoint)
        for item in revision_payloads
    )
    if len(revisions) != len(raw_revisions):
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason="revisions contained a non-object item",
            payload_excerpt=_payload_excerpt(payload),
        )
    for revision in revisions:
        if revision.revision_id.law_id != law_id:
            raise JapanApiPayloadError(
                endpoint=endpoint,
                reason=(
                    "revision list contains a different law id: "
                    f"{revision.revision_id.law_id!r}"
                ),
                payload_excerpt=_payload_excerpt(payload),
            )
    title = revisions[0].title if revisions else law_num
    current_revision_id = revisions[0].revision_id.raw if revisions else ""
    return JPLawHistory(
        law=JPLawIdentity(
            law_id=law_id,
            law_num=law_num,
            law_type=law_type,
            promulgation_date=_optional_str(
                law_info, "promulgation_date", endpoint=endpoint
            ),
            title=title,
            current_revision_id=current_revision_id,
        ),
        revisions=revisions,
    )


def parse_law_data(raw: bytes, *, endpoint: str) -> JPLawData:
    """Parse one official ``law_data`` response without dropping metadata."""

    return JPLawData.from_payload(
        _json_mapping(raw, endpoint=endpoint), endpoint=endpoint
    )


def _json_mapping(raw: bytes, *, endpoint: str) -> Mapping[str, object]:
    try:
        payload = json.loads(raw)
    except UnicodeDecodeError as exc:
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason=f"response is not UTF-8 JSON: {exc}",
            payload_excerpt=raw[:400].decode("utf-8", errors="replace"),
        ) from exc
    except json.JSONDecodeError as exc:
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason=f"response is not JSON: {exc.msg} at byte {exc.pos}",
            payload_excerpt=raw[:400].decode("utf-8", errors="replace"),
        ) from exc
    if not isinstance(payload, Mapping):
        raise JapanApiPayloadError(
            endpoint=endpoint,
            reason="response root must be an object",
            payload_excerpt=repr(payload),
        )
    return payload


def _mapping(
    payload: Mapping[str, object], key: str, *, endpoint: str
) -> Mapping[str, object]:
    value = payload.get(key)
    if isinstance(value, Mapping):
        return cast(Mapping[str, object], value)
    raise JapanApiPayloadError(
        endpoint=endpoint,
        reason=f"{key} must be an object",
        payload_excerpt=_payload_excerpt(payload),
    )


def _required_str(
    payload: Mapping[str, object], key: str, *, endpoint: str
) -> str:
    value = payload.get(key)
    if isinstance(value, str) and value:
        return value
    raise JapanApiPayloadError(
        endpoint=endpoint,
        reason=f"{key} must be a non-empty string",
        payload_excerpt=_payload_excerpt(payload),
    )


def _optional_str(
    payload: Mapping[str, object], key: str, *, endpoint: str
) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if isinstance(value, str):
        return value
    raise JapanApiPayloadError(
        endpoint=endpoint,
        reason=f"{key} must be a string or null",
        payload_excerpt=_payload_excerpt(payload),
    )


def _required_int(
    payload: Mapping[str, object], key: str, *, endpoint: str
) -> int:
    value = payload.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise JapanApiPayloadError(
        endpoint=endpoint,
        reason=f"{key} must be an integer",
        payload_excerpt=_payload_excerpt(payload),
    )


def _optional_int(
    payload: Mapping[str, object], key: str, *, endpoint: str
) -> int | None:
    value = payload.get(key)
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise JapanApiPayloadError(
        endpoint=endpoint,
        reason=f"{key} must be an integer or null",
        payload_excerpt=_payload_excerpt(payload),
    )


def _optional_bool(
    payload: Mapping[str, object], key: str, *, endpoint: str
) -> bool | None:
    value = payload.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    raise JapanApiPayloadError(
        endpoint=endpoint,
        reason=f"{key} must be a boolean or null",
        payload_excerpt=_payload_excerpt(payload),
    )


def _payload_excerpt(payload: Mapping[str, object]) -> str:
    try:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))[:400]
    except (TypeError, ValueError):
        return repr(payload)[:400]
