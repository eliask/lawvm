"""Targeted non-e-Gov source acquisition for the Japan frontend.

This lane is deliberately source-plane only.  It can fetch and persist an
official Gazette, issuing-authority, NDL, or archival manifestation, but a
successful HTTP response remains a candidate until an exact subject and
source policy admit it.  In particular, this module never creates a replay
operation or a commencement fact.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
import hashlib
import json
import re
from typing import TYPE_CHECKING, ClassVar, Literal, Protocol, cast
from urllib.parse import urlsplit

from lawvm.japan.egov_api import JapanHttpResponse
from lawvm.japan.models import JapanNetworkError, content_digest
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.source_bundle import (
    JPSourceManifestation,
    JPSourceSearchAttempt,
)

if TYPE_CHECKING:
    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation

_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


class JPExternalSourceClient(Protocol):
    """Minimal HTTP surface required by the targeted source lane."""

    def fetch_url_response(self, url: str) -> JapanHttpResponse: ...


class JPExternalSourceReader(Protocol):
    """Read-only archive surface for source receipt verification."""

    def get(self, locator: str) -> bytes | None: ...


class JPExternalSourceArchive(JPExternalSourceReader, Protocol):
    """Minimal archive surface for a leased source-store operation.

    Read-only farchive handles may coexist with the acquisition writer.  A
    caller that supplies ``store`` must nevertheless hold the Japan
    single-writer lease (or an equivalent explicitly owned writer boundary).
    """

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class JPExternalSourceRequest:
    """One exact URL/subject request in an alternate-source lane."""

    lane: str
    role: str
    url: str
    locator: str
    subject_id: str
    expected_digest: str = ""
    media_type: str = ""

    def __post_init__(self) -> None:
        for name in ("lane", "role", "url", "locator", "subject_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPExternalSourceRequest.{name} must be non-empty text")
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError(
                "JPExternalSourceRequest.url must be an absolute HTTPS URL"
            )
        if not self.locator.startswith("jp://source/"):
            raise ValueError(
                "JPExternalSourceRequest.locator must be a jp://source/ locator"
            )
        if type(self.expected_digest) is not str:
            raise TypeError("JPExternalSourceRequest.expected_digest must be text")
        if self.expected_digest and _DIGEST_RE.fullmatch(self.expected_digest) is None:
            raise ValueError("JPExternalSourceRequest.expected_digest must be SHA-256 hex")
        if type(self.media_type) is not str:
            raise TypeError("JPExternalSourceRequest.media_type must be text")


ExternalSourceDisposition = Literal[
    "transport_failed",
    "malformed_response",
    "candidate_found",
    "rejected",
]


@dataclass(frozen=True, slots=True)
class JPExternalSourceFetch:
    """Exact response plus a non-authorizing source manifestation candidate."""

    request: JPExternalSourceRequest
    attempt: JPSourceSearchAttempt
    disposition: ExternalSourceDisposition
    response: JapanHttpResponse | None = None
    raw_bytes: bytes = b""
    manifestation: JPSourceManifestation | None = None

    def __post_init__(self) -> None:
        if self.attempt.lane != self.request.lane:
            raise ValueError("external-source attempt lane does not match request")
        if self.attempt.query != self.request.url:
            raise ValueError("external-source attempt query does not match request URL")
        if self.attempt.locator != self.request.locator:
            raise ValueError("external-source attempt locator does not match request")
        if self.disposition != self.attempt.disposition:
            raise ValueError("external-source disposition disagrees with attempt")
        if type(self.raw_bytes) is not bytes:
            raise TypeError("JPExternalSourceFetch.raw_bytes must be bytes")
        if self.manifestation is not None:
            if self.manifestation.subject_id != self.request.subject_id:
                raise ValueError(
                    "external-source manifestation subject does not match request"
                )
            if self.manifestation.locator != self.request.locator:
                raise ValueError(
                    "external-source manifestation locator does not match request"
                )
            if self.manifestation.digest != content_digest(self.raw_bytes):
                raise ValueError(
                    "external-source manifestation digest does not match response bytes"
                )

    @property
    def replay_authorized(self) -> bool:
        """A fetched source candidate can never authorize replay."""

        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "request": {
                "lane": self.request.lane,
                "role": self.request.role,
                "url": self.request.url,
                "locator": self.request.locator,
                "subject_id": self.request.subject_id,
                "expected_digest": self.request.expected_digest,
                "media_type": self.request.media_type,
            },
            "attempt": self.attempt.as_dict(),
            "disposition": self.disposition,
            "response": _response_projection(self.response),
            "digest": content_digest(self.raw_bytes) if self.raw_bytes else "",
            "byte_count": len(self.raw_bytes),
            "manifestation": (
                self.manifestation.as_dict() if self.manifestation is not None else None
            ),
            "replay_authorized": self.replay_authorized,
        }


ExternalSourceStoreStatus = Literal[
    "not_stored",
    "stored",
    "already_present",
    "digest_conflict",
    "write_mismatch",
]

ExternalSourcePageSetDisposition = Literal["complete", "incomplete", "rejected"]
ExternalSourceSubjectProofKind = Literal[
    "publisher_heading",
    "publisher_signature",
]


@dataclass(frozen=True, slots=True)
class JPExternalSourcePageInput:
    """One explicitly numbered publisher page supplied to a page-set audit."""

    page_number: int
    fetched: JPExternalSourceFetch

    def __post_init__(self) -> None:
        if type(self.page_number) is not int or self.page_number < 1:
            raise ValueError("JPExternalSourcePageInput.page_number must be positive")
        if not isinstance(self.fetched, JPExternalSourceFetch):
            raise TypeError("JPExternalSourcePageInput.fetched must be typed")


@dataclass(frozen=True, slots=True)
class JPExternalSourcePageEvidence:
    """Digest-only evidence for one page; publisher bytes stay in the page store."""

    page_number: int
    lane: str
    role: str
    locator: str
    subject_id: str
    disposition: ExternalSourceDisposition
    digest: str
    byte_count: int
    detail: str = ""

    def __post_init__(self) -> None:
        if type(self.page_number) is not int or self.page_number < 1:
            raise ValueError("JPExternalSourcePageEvidence.page_number must be positive")
        for name in ("lane", "role", "locator", "subject_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPExternalSourcePageEvidence.{name} must be non-empty text"
                )
        if type(self.digest) is not str:
            raise TypeError("JPExternalSourcePageEvidence.digest must be text")
        if self.digest and _DIGEST_RE.fullmatch(self.digest) is None:
            raise ValueError("JPExternalSourcePageEvidence.digest must be SHA-256 hex")
        if type(self.byte_count) is not int or self.byte_count < 0:
            raise ValueError(
                "JPExternalSourcePageEvidence.byte_count must be non-negative"
            )
        if type(self.detail) is not str:
            raise TypeError("JPExternalSourcePageEvidence.detail must be text")

    def as_dict(self) -> dict[str, object]:
        return {
            "page_number": self.page_number,
            "lane": self.lane,
            "role": self.role,
            "locator": self.locator,
            "subject_id": self.subject_id,
            "disposition": self.disposition,
            "digest": self.digest,
            "byte_count": self.byte_count,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class JPExternalSourcePageSet:
    """Ordered publisher-page account for a multi-page source artifact.

    A page set is a source/evidence projection only.  It intentionally does
    not concatenate or rewrite publisher bytes; each page remains independently
    identifiable and storable.  The set becomes ``complete`` only when every
    declared page is present exactly once, in declared order, and all pages are
    successful candidates for the same subject/lane/role.
    """

    subject_id: str
    lane: str
    role: str
    expected_page_numbers: tuple[int, ...]
    pages: tuple[JPExternalSourcePageEvidence, ...]
    disposition: ExternalSourcePageSetDisposition
    reason_code: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        for name in ("subject_id", "lane", "role"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPExternalSourcePageSet.{name} is required")
        object.__setattr__(
            self, "expected_page_numbers", tuple(self.expected_page_numbers)
        )
        object.__setattr__(self, "pages", tuple(self.pages))
        if not self.expected_page_numbers:
            raise ValueError("JPExternalSourcePageSet.expected_page_numbers is required")
        if any(
            type(number) is not int or number < 1
            for number in self.expected_page_numbers
        ):
            raise ValueError("expected page numbers must be positive integers")
        if len(set(self.expected_page_numbers)) != len(self.expected_page_numbers):
            raise ValueError("expected page numbers must be unique")
        if not all(isinstance(page, JPExternalSourcePageEvidence) for page in self.pages):
            raise TypeError("JPExternalSourcePageSet.pages must contain typed evidence")
        if self.disposition not in {"complete", "incomplete", "rejected"}:
            raise ValueError("unknown external source page-set disposition")
        for name in ("reason_code", "detail"):
            if type(getattr(self, name)) is not str:
                raise TypeError(f"JPExternalSourcePageSet.{name} must be text")

    @property
    def page_numbers(self) -> tuple[int, ...]:
        return tuple(page.page_number for page in self.pages)

    @property
    def source_unit_ids(self) -> tuple[str, ...]:
        return tuple(page.locator for page in self.pages)

    @property
    def byte_count(self) -> int:
        return sum(page.byte_count for page in self.pages)

    @property
    def digest(self) -> str:
        """Stable digest of page identities, not a fabricated concatenation."""

        rows = [
            self.subject_id,
            self.lane,
            self.role,
            ",".join(str(number) for number in self.expected_page_numbers),
        ]
        rows.extend(
            "\x00".join(
                (
                    str(page.page_number),
                    page.locator,
                    page.digest,
                    str(page.byte_count),
                    page.disposition,
                )
            )
            for page in self.pages
        )
        return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()

    @property
    def artifact_id(self) -> str:
        return f"jp:external-page-set:{self.digest}"

    @property
    def replay_authorized(self) -> bool:
        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "subject_id": self.subject_id,
            "lane": self.lane,
            "role": self.role,
            "expected_page_numbers": list(self.expected_page_numbers),
            "page_numbers": list(self.page_numbers),
            "pages": [page.as_dict() for page in self.pages],
            "source_unit_ids": list(self.source_unit_ids),
            "disposition": self.disposition,
            "reason_code": self.reason_code,
            "detail": self.detail,
            "digest": self.digest,
            "artifact_id": self.artifact_id,
            "byte_count": self.byte_count,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPArchivedExternalSourcePage:
    """One page-set member read back and digest-verified from farchive.

    The raw bytes remain source-plane evidence.  Keeping them paired with the
    typed page identity prevents a later geometry adapter from accidentally
    reading a different locator or silently trusting a stale receipt.
    """

    page_number: int
    locator: str
    digest: str
    raw_bytes: bytes

    def __post_init__(self) -> None:
        if type(self.page_number) is not int or self.page_number < 1:
            raise ValueError("archived external page number must be positive")
        if type(self.locator) is not str or not self.locator.strip():
            raise ValueError("archived external page locator is required")
        if _DIGEST_RE.fullmatch(self.digest) is None:
            raise ValueError("archived external page digest must be SHA-256 hex")
        if type(self.raw_bytes) is not bytes or not self.raw_bytes:
            raise ValueError("archived external page bytes must be non-empty")
        if content_digest(self.raw_bytes) != self.digest:
            raise ValueError("archived external page digest does not match bytes")

    @property
    def byte_count(self) -> int:
        return len(self.raw_bytes)


@dataclass(frozen=True, slots=True)
class JPArchivedExternalSourcePageSet:
    """A receipt plus exact page bytes verified by a read-only archive.

    This carrier is still source/evidence only.  Receipt readback never admits
    a source subject or grants replay authority; callers must cross a separate
    typed subject/temporal promotion boundary.
    """

    receipt_locator: str
    page_set: JPExternalSourcePageSet
    pages: tuple[JPArchivedExternalSourcePage, ...]
    source_policy_status: str
    schema_version: str
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.receipt_locator) is not str or not self.receipt_locator.strip():
            raise ValueError("archived page-set receipt locator is required")
        if not isinstance(self.page_set, JPExternalSourcePageSet):
            raise TypeError("archived page-set must be typed")
        pages = tuple(self.pages)
        if not all(isinstance(page, JPArchivedExternalSourcePage) for page in pages):
            raise TypeError("archived page-set pages must be typed")
        object.__setattr__(self, "pages", pages)
        if tuple(page.page_number for page in pages) != self.page_set.page_numbers:
            raise ValueError("archived page order disagrees with page-set evidence")
        if type(self.source_policy_status) is not str or not self.source_policy_status.strip():
            raise ValueError("archived page-set source policy status is required")
        if type(self.schema_version) is not str or not self.schema_version.strip():
            raise ValueError("archived page-set schema version is required")

    def page(self, page_number: int) -> JPArchivedExternalSourcePage | None:
        """Return one exact page, without widening to another page number."""

        return next(
            (page for page in self.pages if page.page_number == page_number),
            None,
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "receipt_locator": self.receipt_locator,
            "page_set": self.page_set.as_dict(),
            "pages": [
                {
                    "page_number": page.page_number,
                    "locator": page.locator,
                    "digest": page.digest,
                    "byte_count": page.byte_count,
                }
                for page in self.pages
            ],
            "source_policy_status": self.source_policy_status,
            "schema_version": self.schema_version,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPExternalSourceEvidenceRecord:
    """Durable source-only dossier for a reviewed page/layout witness.

    The record joins page-set identity, geometry-bound subject/instrument spans,
    and a typed date fact.  It is a review artifact, not a commencement permit;
    the legal-state temporal admission seam still checks the exact subject and
    branch independently.
    """

    page_set_receipt_locator: str
    page_set_digest: str
    subject_witness: JPExternalSourceSubjectWitness
    instrument_binding: JPExternalSourceSpanBinding
    subject_line_number: int
    instrument_line_number: int
    instrument_id: str
    subject_id: str
    appointed_by: str
    effective_date: date
    layout_page_number: int
    layout_artifact_digest: str
    layout_word_count: int
    layout_line_count: int
    source_policy_status: str
    instrument_line_numbers: tuple[int, ...] = ()
    rule_id: str = "japan.external.source_evidence_record.v1"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "page_set_receipt_locator",
            "page_set_digest",
            "instrument_id",
            "subject_id",
            "appointed_by",
            "layout_artifact_digest",
            "source_policy_status",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if _DIGEST_RE.fullmatch(self.page_set_digest) is None:
            raise ValueError("page_set_digest must be SHA-256 hex")
        if _DIGEST_RE.fullmatch(self.layout_artifact_digest) is None:
            raise ValueError("layout_artifact_digest must be SHA-256 hex")
        if not isinstance(self.subject_witness, JPExternalSourceSubjectWitness):
            raise TypeError("subject_witness must be typed")
        if not isinstance(self.instrument_binding, JPExternalSourceSpanBinding):
            raise TypeError("instrument_binding must be typed")
        if type(self.effective_date) is not date:
            raise TypeError("effective_date must be datetime.date")
        for name in (
            "subject_line_number",
            "instrument_line_number",
            "layout_page_number",
            "layout_word_count",
            "layout_line_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if type(self.instrument_line_numbers) is not tuple:
            raise TypeError("instrument_line_numbers must be a tuple")
        if any(
            type(item) is not int or item < 0
            for item in self.instrument_line_numbers
        ):
            raise ValueError(
                "instrument_line_numbers must contain non-negative integers"
            )
        if len(set(self.instrument_line_numbers)) != len(self.instrument_line_numbers):
            raise ValueError("instrument_line_numbers must be unique")
        if self.instrument_line_numbers and (
            self.instrument_line_numbers[0] != self.instrument_line_number
        ):
            raise ValueError(
                "instrument_line_numbers must start at instrument_line_number"
            )
        if self.layout_page_number < 1:
            raise ValueError("layout_page_number must be positive")
        if self.subject_witness.subject_id != self.subject_id:
            raise ValueError("subject witness does not match evidence subject")
        if self.instrument_binding.subject_id != self.subject_id:
            raise ValueError("instrument binding does not match evidence subject")

    def as_dict(self) -> dict[str, object]:
        return {
            "page_set_receipt_locator": self.page_set_receipt_locator,
            "page_set_digest": self.page_set_digest,
            "subject_witness": self.subject_witness.as_dict(),
            "instrument_binding": self.instrument_binding.as_dict(),
            "subject_line_number": self.subject_line_number,
            "instrument_line_number": self.instrument_line_number,
            **(
                {"instrument_line_numbers": list(self.instrument_line_numbers)}
                if self.instrument_line_numbers
                else {}
            ),
            "instrument_id": self.instrument_id,
            "subject_id": self.subject_id,
            "appointed_by": self.appointed_by,
            "effective_date": self.effective_date.isoformat(),
            "layout_page_number": self.layout_page_number,
            "layout_artifact_digest": self.layout_artifact_digest,
            "layout_word_count": self.layout_word_count,
            "layout_line_count": self.layout_line_count,
            "source_policy_status": self.source_policy_status,
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPExternalSourceSpanBinding:
    """Exact page-local text coordinates for a source-only manifestation.

    The extracted text is an observation overlay.  Its digest and coordinates
    bind a reviewer to one publisher page, but the carrier intentionally has no
    operation or temporal interpretation.
    """

    page_set_digest: str
    page_number: int
    locator: str
    subject_id: str
    page_digest: str
    extracted_text_digest: str
    char_start: int
    char_end: int
    text: str
    extraction_method: str
    layout_line_numbers: tuple[int, ...] = ()
    rule_id: str = "japan.external.source_span.v1"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "page_set_digest",
            "page_digest",
            "extracted_text_digest",
        ):
            value = getattr(self, name)
            if type(value) is not str or _DIGEST_RE.fullmatch(value) is None:
                raise ValueError(
                    f"JPExternalSourceSpanBinding.{name} must be SHA-256 hex"
                )
        for name in ("locator", "subject_id", "extraction_method", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPExternalSourceSpanBinding.{name} must be non-empty text"
                )
        if type(self.page_number) is not int or self.page_number < 1:
            raise ValueError("JPExternalSourceSpanBinding.page_number must be positive")
        if type(self.char_start) is not int or type(self.char_end) is not int:
            raise TypeError("source span character bounds must be integers")
        if self.char_start < 0 or self.char_end <= self.char_start:
            raise ValueError("source span character bounds must be non-empty")
        if type(self.text) is not str or not self.text:
            raise ValueError("JPExternalSourceSpanBinding.text must be non-empty")
        if type(self.layout_line_numbers) is not tuple:
            raise TypeError("layout_line_numbers must be a tuple")
        if any(type(item) is not int or item < 0 for item in self.layout_line_numbers):
            raise ValueError("layout_line_numbers must contain non-negative integers")
        if len(set(self.layout_line_numbers)) != len(self.layout_line_numbers):
            raise ValueError("layout_line_numbers must be unique")

    def as_dict(self) -> dict[str, object]:
        return {
            "page_set_digest": self.page_set_digest,
            "page_number": self.page_number,
            "locator": self.locator,
            "subject_id": self.subject_id,
            "page_digest": self.page_digest,
            "extracted_text_digest": self.extracted_text_digest,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "text": self.text,
            "extraction_method": self.extraction_method,
            **(
                {"layout_line_numbers": list(self.layout_line_numbers)}
                if self.layout_line_numbers
                else {}
            ),
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPExternalSourceSubjectWitness:
    """Independent source-plane proof for one page-set subject.

    A request/page-set ``subject_id`` is caller-declared metadata.  It is not
    sufficient to promote a page span into a commencement witness.  This
    carrier records the separate exact page-local (or externally adjudicated)
    subject evidence that a reviewer accepted for the same source page.  It
    remains evidence only; temporal admission performs the exact page-set and
    subject checks again.
    """

    subject_id: str
    binding: JPExternalSourceSpanBinding
    proof_kind: ExternalSourceSubjectProofKind
    rule_id: str = "japan.external.subject_witness.v1"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.subject_id) is not str or not self.subject_id.strip():
            raise ValueError("JPExternalSourceSubjectWitness.subject_id is required")
        if not isinstance(self.binding, JPExternalSourceSpanBinding):
            raise TypeError("JPExternalSourceSubjectWitness.binding must be typed")
        if self.binding.subject_id != self.subject_id:
            raise ValueError(
                "subject witness subject must match its exact source span binding"
            )
        if self.proof_kind not in {
            "publisher_heading",
            "publisher_signature",
        }:
            raise ValueError("unknown external source subject proof kind")
        if self.rule_id != "japan.external.subject_witness.v1":
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "subject_id": self.subject_id,
            "binding": self.binding.as_dict(),
            "proof_kind": self.proof_kind,
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPExternalSourceStoreReceipt:
    """Receipt for a single-writer archive store attempt."""

    locator: str
    status: ExternalSourceStoreStatus
    digest: str
    byte_count: int
    detail: str = ""

    def __post_init__(self) -> None:
        if type(self.locator) is not str or not self.locator.strip():
            raise ValueError("JPExternalSourceStoreReceipt.locator is required")
        if type(self.digest) is not str:
            raise TypeError("JPExternalSourceStoreReceipt.digest must be text")
        if type(self.byte_count) is not int or self.byte_count < 0:
            raise ValueError("JPExternalSourceStoreReceipt.byte_count must be non-negative")
        if type(self.detail) is not str:
            raise TypeError("JPExternalSourceStoreReceipt.detail must be text")

    @property
    def replay_authorized(self) -> bool:
        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "locator": self.locator,
            "status": self.status,
            "digest": self.digest,
            "byte_count": self.byte_count,
            "detail": self.detail,
            "replay_authorized": self.replay_authorized,
        }


def fetch_japan_external_source(
    client: JPExternalSourceClient, request: JPExternalSourceRequest
) -> JPExternalSourceFetch:
    """Fetch one HTTPS source and retain every response outcome."""

    try:
        response = client.fetch_url_response(request.url)
    except JapanNetworkError as exc:
        detail = f"{exc.reason}; {exc.detail}"[:400]
        attempt = JPSourceSearchAttempt(
            lane=request.lane,
            query=request.url,
            disposition="transport_failed",
            locator=request.locator,
            detail=detail,
        )
        return JPExternalSourceFetch(
            request=request,
            attempt=attempt,
            disposition="transport_failed",
        )

    if not response.is_success:
        attempt = JPSourceSearchAttempt(
            lane=request.lane,
            query=request.url,
            disposition="transport_failed",
            locator=request.locator,
            detail=(
                f"HTTP {response.status_code}; {response.body_preview}"
            )[:400],
        )
        return JPExternalSourceFetch(
            request=request,
            attempt=attempt,
            disposition="transport_failed",
            response=response,
            raw_bytes=response.body,
        )

    if not response.body:
        attempt = JPSourceSearchAttempt(
            lane=request.lane,
            query=request.url,
            disposition="malformed_response",
            locator=request.locator,
            detail="successful source response had an empty body",
        )
        return JPExternalSourceFetch(
            request=request,
            attempt=attempt,
            disposition="malformed_response",
            response=response,
        )

    digest = content_digest(response.body)
    if response.body_digest and response.body_digest != digest:
        attempt = JPSourceSearchAttempt(
            lane=request.lane,
            query=request.url,
            disposition="malformed_response",
            locator=request.locator,
            detail=(
                "response envelope digest disagrees with body: "
                f"declared={response.body_digest}; actual={digest}"
            )[:400],
        )
        return JPExternalSourceFetch(
            request=request,
            attempt=attempt,
            disposition="malformed_response",
            response=response,
            raw_bytes=response.body,
        )
    media_type = request.media_type or response.content_type
    rejection_reason = ""
    disposition: ExternalSourceDisposition = "candidate_found"
    if request.expected_digest and request.expected_digest != digest:
        disposition = "rejected"
        rejection_reason = "japan_external_source_digest_mismatch"
    manifestation = JPSourceManifestation(
        role=request.role,
        lane=request.lane,
        locator=request.locator,
        digest=digest,
        artifact_id=f"jp:external:{digest}",
        subject_id=request.subject_id,
        admitted=False,
        rejection_reason=rejection_reason,
        encoding="",
        character_count=0,
    )
    detail = (
        f"digest={digest}; media_type={media_type}"
        if disposition == "candidate_found"
        else f"expected_digest={request.expected_digest}; actual_digest={digest}"
    )
    attempt = JPSourceSearchAttempt(
        lane=request.lane,
        query=request.url,
        disposition=disposition,
        locator=request.locator,
        detail=detail,
    )
    return JPExternalSourceFetch(
        request=request,
        attempt=attempt,
        disposition=disposition,
        response=response,
        raw_bytes=response.body,
        manifestation=manifestation,
    )


def assemble_japan_external_source_page_set(
    *,
    subject_id: str,
    lane: str,
    role: str,
    expected_page_numbers: tuple[int, ...],
    pages: tuple[JPExternalSourcePageInput, ...],
) -> JPExternalSourcePageSet:
    """Account for an ordered multi-page source without joining publisher bytes.

    The function is intentionally usable before archive storage: it consumes
    fetch receipts, emits digest-only page evidence, and returns a typed
    incomplete/rejected result for every structural problem.  A complete page
    set still remains ``replay_authorized=False`` until a separate source
    policy admits its subject and legal role.
    """

    if type(subject_id) is not str or not subject_id.strip():
        raise ValueError("subject_id must be non-empty text")
    if type(lane) is not str or not lane.strip():
        raise ValueError("lane must be non-empty text")
    if type(role) is not str or not role.strip():
        raise ValueError("role must be non-empty text")
    expected = tuple(expected_page_numbers)
    if not expected:
        raise ValueError("expected_page_numbers must be non-empty")
    evidence = tuple(
        JPExternalSourcePageEvidence(
            page_number=item.page_number,
            lane=item.fetched.request.lane,
            role=item.fetched.request.role,
            locator=item.fetched.request.locator,
            subject_id=item.fetched.request.subject_id,
            disposition=item.fetched.disposition,
            digest=(
                item.fetched.manifestation.digest
                if item.fetched.manifestation is not None
                else (
                    content_digest(item.fetched.raw_bytes)
                    if item.fetched.raw_bytes
                    else ""
                )
            ),
            byte_count=len(item.fetched.raw_bytes),
            detail=item.fetched.attempt.detail,
        )
        for item in pages
    )
    page_numbers = tuple(page.page_number for page in evidence)
    reason_code = ""
    detail = ""
    disposition: ExternalSourcePageSetDisposition = "complete"
    if len(set(page_numbers)) != len(page_numbers):
        disposition = "rejected"
        reason_code = "japan_external_page_set_duplicate_page"
        detail = f"page_numbers={page_numbers}"
    elif page_numbers != expected:
        disposition = "incomplete" if set(page_numbers) != set(expected) else "rejected"
        reason_code = (
            "japan_external_page_set_missing_page"
            if disposition == "incomplete"
            else "japan_external_page_set_out_of_order"
        )
        detail = f"expected={expected}; actual={page_numbers}"
    elif any(page.disposition != "candidate_found" for page in evidence):
        disposition = "rejected"
        reason_code = "japan_external_page_set_page_not_candidate"
        detail = "; ".join(
            f"page={page.page_number}:{page.disposition}" for page in evidence
        )
    elif any(
        page.subject_id != subject_id or page.lane != lane or page.role != role
        for page in evidence
    ):
        disposition = "rejected"
        reason_code = "japan_external_page_set_subject_or_role_mismatch"
        detail = "; ".join(
            f"page={page.page_number}:subject={page.subject_id};"
            f"lane={page.lane};role={page.role}"
            for page in evidence
            if page.subject_id != subject_id or page.lane != lane or page.role != role
        )
    elif not evidence:
        disposition = "incomplete"
        reason_code = "japan_external_page_set_missing_page"
        detail = f"expected={expected}; actual=()"
    return JPExternalSourcePageSet(
        subject_id=subject_id,
        lane=lane,
        role=role,
        expected_page_numbers=expected,
        pages=evidence,
        disposition=disposition,
        reason_code=reason_code,
        detail=detail,
    )


class _ExternalPageSetReceiptShapeError(ValueError):
    """Internal, named failure for a malformed archived page-set receipt."""


def _receipt_mapping(value: object, *, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise _ExternalPageSetReceiptShapeError(f"{field} must be an object")
    return cast(Mapping[str, object], value)


def _receipt_value(
    mapping: Mapping[str, object], key: str, *, field: str
) -> object:
    if key not in mapping:
        raise _ExternalPageSetReceiptShapeError(f"{field}.{key} is missing")
    return mapping[key]


def _receipt_text(mapping: Mapping[str, object], key: str, *, field: str) -> str:
    value = _receipt_value(mapping, key, field=field)
    if type(value) is not str or not value.strip():
        raise _ExternalPageSetReceiptShapeError(f"{field}.{key} must be non-empty text")
    return value


def _receipt_bool(mapping: Mapping[str, object], key: str, *, field: str) -> bool:
    value = _receipt_value(mapping, key, field=field)
    if type(value) is not bool:
        raise _ExternalPageSetReceiptShapeError(f"{field}.{key} must be boolean")
    return value


def _receipt_positive_int(value: object, *, field: str) -> int:
    if type(value) is not int or value < 1:
        raise _ExternalPageSetReceiptShapeError(f"{field} must be a positive integer")
    return value


def _receipt_nonnegative_int(value: object, *, field: str) -> int:
    if type(value) is not int or value < 0:
        raise _ExternalPageSetReceiptShapeError(
            f"{field} must be a non-negative integer"
        )
    return value


def _receipt_page_numbers(value: object, *, field: str) -> tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise _ExternalPageSetReceiptShapeError(f"{field} must be a non-empty array")
    numbers = tuple(
        _receipt_positive_int(item, field=f"{field}[{index}]")
        for index, item in enumerate(value)
    )
    if len(set(numbers)) != len(numbers):
        raise _ExternalPageSetReceiptShapeError(f"{field} must contain unique pages")
    return numbers


def _parse_archived_page_set_receipt(
    raw: bytes,
    *,
    receipt_locator: str,
) -> tuple[JPExternalSourcePageSet, tuple[JPExternalSourcePageEvidence, ...], str, str]:
    """Parse the JSON boundary into typed page evidence only."""

    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _ExternalPageSetReceiptShapeError(
            f"receipt JSON is not decodable: {type(exc).__name__}"
        ) from exc
    root = _receipt_mapping(payload, field="receipt")
    schema_version = _receipt_text(root, "schema_version", field="receipt")
    if schema_version != "lawvm.japan.external_page_set_receipt.v1":
        raise _ExternalPageSetReceiptShapeError(
            f"unsupported page-set receipt schema: {schema_version}"
        )
    if _receipt_bool(root, "replay_authorized", field="receipt"):
        raise _ExternalPageSetReceiptShapeError(
            "page-set receipt cannot carry replay authority"
        )
    source_policy_status = _receipt_text(
        root, "source_policy_status", field="receipt"
    )
    page_set_payload = _receipt_mapping(
        _receipt_value(root, "page_set", field="receipt"), field="receipt.page_set"
    )
    subject_id = _receipt_text(page_set_payload, "subject_id", field="receipt.page_set")
    lane = _receipt_text(page_set_payload, "lane", field="receipt.page_set")
    role = _receipt_text(page_set_payload, "role", field="receipt.page_set")
    expected_numbers = _receipt_page_numbers(
        _receipt_value(page_set_payload, "expected_page_numbers", field="receipt.page_set"),
        field="receipt.page_set.expected_page_numbers",
    )
    disposition = _receipt_text(page_set_payload, "disposition", field="receipt.page_set")
    if disposition not in {"complete", "incomplete", "rejected"}:
        raise _ExternalPageSetReceiptShapeError(
            f"unknown page-set disposition: {disposition}"
        )
    reason_code = page_set_payload.get("reason_code", "")
    detail = page_set_payload.get("detail", "")
    if type(reason_code) is not str or type(detail) is not str:
        raise _ExternalPageSetReceiptShapeError(
            "receipt.page_set.reason_code/detail must be text"
        )
    pages_payload = _receipt_value(page_set_payload, "pages", field="receipt.page_set")
    if not isinstance(pages_payload, list):
        raise _ExternalPageSetReceiptShapeError("receipt.page_set.pages must be an array")
    evidence: list[JPExternalSourcePageEvidence] = []
    for index, item in enumerate(pages_payload):
        page_payload = _receipt_mapping(
            item, field=f"receipt.page_set.pages[{index}]"
        )
        page_field = f"receipt.page_set.pages[{index}]"
        number = _receipt_positive_int(
            _receipt_value(page_payload, "page_number", field=page_field),
            field=f"{page_field}.page_number",
        )
        page_lane = _receipt_text(page_payload, "lane", field=page_field)
        page_role = _receipt_text(page_payload, "role", field=page_field)
        locator = _receipt_text(page_payload, "locator", field=page_field)
        page_subject = _receipt_text(page_payload, "subject_id", field=page_field)
        page_disposition = _receipt_text(page_payload, "disposition", field=page_field)
        if page_disposition not in {
            "transport_failed",
            "malformed_response",
            "candidate_found",
            "rejected",
        }:
            raise _ExternalPageSetReceiptShapeError(
                f"{page_field}.disposition is not an external-source disposition"
            )
        digest = _receipt_text(page_payload, "digest", field=page_field)
        if _DIGEST_RE.fullmatch(digest) is None:
            raise _ExternalPageSetReceiptShapeError(
                f"{page_field}.digest must be SHA-256 hex"
            )
        byte_count = _receipt_nonnegative_int(
            _receipt_value(page_payload, "byte_count", field=page_field),
            field=f"{page_field}.byte_count",
        )
        page_detail = page_payload.get("detail", "")
        if type(page_detail) is not str:
            raise _ExternalPageSetReceiptShapeError(f"{page_field}.detail must be text")
        evidence.append(
            JPExternalSourcePageEvidence(
                page_number=number,
                lane=page_lane,
                role=page_role,
                locator=locator,
                subject_id=page_subject,
                disposition=page_disposition,
                digest=digest,
                byte_count=byte_count,
                detail=page_detail,
            )
        )
    page_set = JPExternalSourcePageSet(
        subject_id=subject_id,
        lane=lane,
        role=role,
        expected_page_numbers=expected_numbers,
        pages=tuple(evidence),
        disposition=disposition,
        reason_code=reason_code,
        detail=detail,
    )
    declared_digest = _receipt_text(page_set_payload, "digest", field="receipt.page_set")
    if declared_digest != page_set.digest:
        raise _ExternalPageSetReceiptShapeError(
            "receipt.page_set.digest disagrees with typed page-set evidence"
        )
    declared_numbers = _receipt_page_numbers(
        _receipt_value(page_set_payload, "page_numbers", field="receipt.page_set"),
        field="receipt.page_set.page_numbers",
    )
    if declared_numbers != page_set.page_numbers:
        raise _ExternalPageSetReceiptShapeError(
            "receipt.page_set.page_numbers disagrees with page evidence order"
        )
    declared_artifact = _receipt_text(
        page_set_payload, "artifact_id", field="receipt.page_set"
    )
    if declared_artifact != page_set.artifact_id:
        raise _ExternalPageSetReceiptShapeError(
            "receipt.page_set.artifact_id disagrees with typed page-set digest"
        )
    declared_source_units = _receipt_value(
        page_set_payload, "source_unit_ids", field="receipt.page_set"
    )
    if not isinstance(declared_source_units, list) or tuple(declared_source_units) != page_set.source_unit_ids:
        raise _ExternalPageSetReceiptShapeError(
            "receipt.page_set.source_unit_ids disagrees with page evidence"
        )
    if _receipt_bool(page_set_payload, "replay_authorized", field="receipt.page_set"):
        raise _ExternalPageSetReceiptShapeError(
            "receipt.page_set.replay_authorized must be false"
        )
    return page_set, tuple(evidence), source_policy_status, schema_version


def read_japan_external_source_page_set(
    archive: JPExternalSourceReader,
    receipt_locator: str,
    *,
    expected_subject_id: str = "",
    expected_lane: str = "",
    expected_role: str = "",
) -> StageResult[JPArchivedExternalSourcePageSet | None]:
    """Read and verify one archived page-set receipt and all page bytes.

    This is a source-plane readback gate.  It never trusts a receipt's digest
    without re-reading the addressed bytes, and it never turns a complete
    page-set into replay authority.
    """

    if type(receipt_locator) is not str or not receipt_locator.strip():
        raise ValueError("receipt_locator must be non-empty text")
    receipt_raw = archive.get(receipt_locator)
    if receipt_raw is None:
        residual = Residual(
            kind="japan_external_page_set_receipt_missing",
            reason="archived page-set receipt locator is absent",
            scope=receipt_locator,
            source_unit_id=receipt_locator,
            text=receipt_locator,
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_page_set_archive_read", total=1, residual=1,
            totality_claimed=True,
        ))
    try:
        page_set, evidence, source_policy_status, schema_version = (
            _parse_archived_page_set_receipt(receipt_raw, receipt_locator=receipt_locator)
        )
    except _ExternalPageSetReceiptShapeError as exc:
        residual = Residual(
            kind="japan_external_page_set_receipt_malformed",
            reason="archived page-set receipt failed typed schema validation",
            scope=receipt_locator,
            source_unit_id=receipt_locator,
            text=str(exc)[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_page_set_archive_read", total=1, residual=1,
            totality_claimed=True,
        ))

    residuals: list[Residual] = []
    if expected_subject_id and page_set.subject_id != expected_subject_id:
        residuals.append(Residual(
            kind="japan_external_page_set_subject_mismatch",
            reason="archived page-set subject differs from the requested subject",
            scope=receipt_locator,
            source_unit_id=receipt_locator,
            text=f"expected={expected_subject_id}; actual={page_set.subject_id}"[:400],
            blocking=True,
        ))
    if expected_lane and page_set.lane != expected_lane:
        residuals.append(Residual(
            kind="japan_external_page_set_lane_mismatch",
            reason="archived page-set lane differs from the requested lane",
            scope=receipt_locator,
            source_unit_id=receipt_locator,
            text=f"expected={expected_lane}; actual={page_set.lane}"[:400],
            blocking=True,
        ))
    if expected_role and page_set.role != expected_role:
        residuals.append(Residual(
            kind="japan_external_page_set_role_mismatch",
            reason="archived page-set role differs from the requested role",
            scope=receipt_locator,
            source_unit_id=receipt_locator,
            text=f"expected={expected_role}; actual={page_set.role}"[:400],
            blocking=True,
        ))
    pages: list[JPArchivedExternalSourcePage] = []
    for page in evidence:
        raw = archive.get(page.locator)
        if raw is None:
            residuals.append(Residual(
                kind="japan_external_page_missing",
                reason="page-set receipt addresses a page absent from the archive",
                scope=page_set.subject_id,
                source_unit_id=page.locator,
                text=page.locator,
                blocking=True,
            ))
            continue
        actual_digest = content_digest(raw)
        if actual_digest != page.digest:
            residuals.append(Residual(
                kind="japan_external_page_digest_mismatch",
                reason="page bytes do not match the digest committed by the receipt",
                scope=page_set.subject_id,
                source_unit_id=page.locator,
                text=f"expected={page.digest}; actual={actual_digest}"[:400],
                blocking=True,
            ))
            continue
        if len(raw) != page.byte_count:
            residuals.append(Residual(
                kind="japan_external_page_byte_count_mismatch",
                reason="page bytes do not match the receipt byte count",
                scope=page_set.subject_id,
                source_unit_id=page.locator,
                text=f"expected={page.byte_count}; actual={len(raw)}"[:400],
                blocking=True,
            ))
            continue
        pages.append(JPArchivedExternalSourcePage(
            page_number=page.page_number,
            locator=page.locator,
            digest=page.digest,
            raw_bytes=raw,
        ))
    if residuals:
        return StageResult(value=None, residuals=tuple(residuals), coverage=CoverageCertificate(
            unit="japan_external_page_set_archive_read", total=1, residual=1,
            totality_claimed=True,
        ))
    archived = JPArchivedExternalSourcePageSet(
        receipt_locator=receipt_locator,
        page_set=page_set,
        pages=tuple(pages),
        source_policy_status=source_policy_status,
        schema_version=schema_version,
    )
    return StageResult(value=archived, coverage=CoverageCertificate(
        unit="japan_external_page_set_archive_read", total=1, owned=1,
        totality_claimed=True,
    ))


def build_japan_external_source_evidence_record(
    archived: JPArchivedExternalSourcePageSet,
    layout: "JPAttachmentLayoutObservation",
    *,
    subject_binding: JPExternalSourceSpanBinding,
    instrument_binding: JPExternalSourceSpanBinding,
    subject_line_number: int,
    instrument_line_number: int,
    instrument_id: str,
    subject_id: str,
    appointed_by: str,
    effective_date: date,
) -> StageResult[JPExternalSourceEvidenceRecord | None]:
    """Join exact geometry/span witnesses into a durable evidence record."""

    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation

    if not isinstance(archived, JPArchivedExternalSourcePageSet):
        raise TypeError("archived must be JPArchivedExternalSourcePageSet")
    if not isinstance(layout, JPAttachmentLayoutObservation):
        raise TypeError("layout must be JPAttachmentLayoutObservation")
    if not isinstance(subject_binding, JPExternalSourceSpanBinding):
        raise TypeError("subject_binding must be typed")
    if not isinstance(instrument_binding, JPExternalSourceSpanBinding):
        raise TypeError("instrument_binding must be typed")
    if type(subject_line_number) is not int or subject_line_number < 0:
        raise ValueError("subject_line_number must be non-negative")
    if type(instrument_line_number) is not int or instrument_line_number < 0:
        raise ValueError("instrument_line_number must be non-negative")
    if type(effective_date) is not date:
        raise TypeError("effective_date must be datetime.date")
    residuals: list[Residual] = []
    page = archived.page(layout.page_number)
    if not layout.complete:
        residuals.append(Residual(
            kind="japan_external_evidence_layout_incomplete",
            reason="durable source evidence requires a complete geometry observation",
            scope=archived.page_set.subject_id,
            source_unit_id=layout.locator,
            text=layout.locator,
            blocking=True,
        ))
    if page is None or page.locator != layout.locator or page.digest != layout.artifact_digest:
        residuals.append(Residual(
            kind="japan_external_evidence_layout_identity_mismatch",
            reason="geometry observation is not bound to an archived page-set member",
            scope=archived.page_set.subject_id,
            source_unit_id=layout.locator,
            text=(
                f"layout_locator={layout.locator}; layout_digest={layout.artifact_digest}; "
                f"page={page!r}"
            )[:400],
            blocking=True,
        ))
    if archived.page_set.digest != subject_binding.page_set_digest:
        residuals.append(Residual(
            kind="japan_external_evidence_subject_page_set_mismatch",
            reason="subject span is bound to a different page-set commitment",
            scope=subject_id,
            source_unit_id=subject_binding.locator,
            text=f"expected={archived.page_set.digest}; actual={subject_binding.page_set_digest}"[:400],
            blocking=True,
        ))
    if archived.page_set.digest != instrument_binding.page_set_digest:
        residuals.append(Residual(
            kind="japan_external_evidence_instrument_page_set_mismatch",
            reason="instrument span is bound to a different page-set commitment",
            scope=subject_id,
            source_unit_id=instrument_binding.locator,
            text=f"expected={archived.page_set.digest}; actual={instrument_binding.page_set_digest}"[:400],
            blocking=True,
        ))
    if subject_binding.subject_id != subject_id or instrument_binding.subject_id != subject_id:
        residuals.append(Residual(
            kind="japan_external_evidence_subject_mismatch",
            reason="source spans do not identify the requested subject",
            scope=subject_id,
            source_unit_id=archived.page_set.artifact_id,
            text=(
                f"subject={subject_binding.subject_id}; instrument={instrument_binding.subject_id}; "
                f"requested={subject_id}"
            )[:400],
            blocking=True,
        ))
    instrument_line_numbers = instrument_binding.layout_line_numbers or (
        instrument_line_number,
    )
    if instrument_line_numbers[0] != instrument_line_number:
        residuals.append(Residual(
            kind="japan_external_evidence_instrument_line_order_unresolved",
            reason="multi-line instrument binding does not start at its declared line",
            scope=subject_id,
            source_unit_id=layout.locator,
            text=(
                f"declared={instrument_line_number}; "
                f"bound={instrument_line_numbers}"
            )[:400],
            blocking=True,
        ))
    line_bindings = (
        ((subject_line_number,), subject_binding, "subject"),
        (instrument_line_numbers, instrument_binding, "instrument"),
    )
    for line_numbers, binding, label in line_bindings:
        matches = tuple(
            line
            for number in line_numbers
            for line in layout.lines
            if line.line_number == number
        )
        expected_text = "".join(line.text for line in matches)
        if len(matches) != len(line_numbers):
            residuals.append(Residual(
                kind="japan_external_evidence_layout_line_unresolved",
                reason=f"geometry observation does not identify every {label} line",
                scope=subject_id,
                source_unit_id=layout.locator,
                text=f"line_numbers={line_numbers}; matches={len(matches)}",
                blocking=True,
            ))
        elif expected_text != binding.text:
            residuals.append(Residual(
                kind="japan_external_evidence_layout_text_mismatch",
                reason=f"{label} binding text differs from its geometry lines",
                scope=subject_id,
                source_unit_id=layout.locator,
                text=(
                    f"lines={expected_text}; binding={binding.text}"
                )[:400],
                blocking=True,
            ))
    if residuals:
        return StageResult(value=None, residuals=tuple(residuals), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_record", total=1, residual=1,
            totality_claimed=True,
        ))
    record = JPExternalSourceEvidenceRecord(
        page_set_receipt_locator=archived.receipt_locator,
        page_set_digest=archived.page_set.digest,
        subject_witness=JPExternalSourceSubjectWitness(
            subject_id=subject_id,
            binding=subject_binding,
            proof_kind="publisher_heading",
        ),
        instrument_binding=instrument_binding,
        subject_line_number=subject_line_number,
        instrument_line_number=instrument_line_number,
        instrument_line_numbers=instrument_binding.layout_line_numbers,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
        effective_date=effective_date,
        layout_page_number=layout.page_number,
        layout_artifact_digest=layout.artifact_digest,
        layout_word_count=layout.word_count,
        layout_line_count=len(layout.lines),
        source_policy_status=archived.source_policy_status,
    )
    return StageResult(value=record, coverage=CoverageCertificate(
        unit="japan_external_source_evidence_record", total=1, owned=1,
        totality_claimed=True,
    ))


def read_japan_external_source_evidence_record(
    archive: JPExternalSourceReader,
    evidence_locator: str,
    *,
    expected_subject_id: str = "",
) -> StageResult[JPExternalSourceEvidenceRecord | None]:
    """Recompute and verify one stored geometry/evidence dossier.

    The JSON receipt is a projection.  Its authority-bearing fields are not
    trusted: page-set bytes, geometry lines, span bindings, and the typed date
    are rebuilt/checked before the record is returned as source evidence.
    """

    if type(evidence_locator) is not str or not evidence_locator.strip():
        raise ValueError("evidence_locator must be non-empty text")
    raw = archive.get(evidence_locator)
    if raw is None:
        residual = Residual(
            kind="japan_external_source_evidence_receipt_missing",
            reason="archived external-source evidence receipt locator is absent",
            scope=evidence_locator,
            source_unit_id=evidence_locator,
            text=evidence_locator,
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    try:
        payload = json.loads(raw)
        root = _receipt_mapping(payload, field="evidence_receipt")
        schema_version = _receipt_text(root, "schema_version", field="evidence_receipt")
        if schema_version != "lawvm.japan.external_source_evidence.v1":
            raise _ExternalPageSetReceiptShapeError(
                f"unsupported evidence receipt schema: {schema_version}"
            )
        if _receipt_bool(root, "replay_authorized", field="evidence_receipt"):
            raise _ExternalPageSetReceiptShapeError(
                "evidence receipt cannot carry replay authority"
            )
        page_set_locator = _receipt_text(
            root, "page_set_receipt_locator", field="evidence_receipt"
        )
        stored_page_set_projection = _receipt_mapping(
            _receipt_value(root, "page_set", field="evidence_receipt"),
            field="evidence_receipt.page_set",
        )
        stored_layout_projection = _receipt_mapping(
            _receipt_value(root, "layout", field="evidence_receipt"),
            field="evidence_receipt.layout",
        )
        stored_instrument_witness = _receipt_mapping(
            _receipt_value(root, "appointing_witness", field="evidence_receipt"),
            field="evidence_receipt.appointing_witness",
        )
        source_policy_status = _receipt_text(
            root, "source_policy_status", field="evidence_receipt"
        )
        evidence_payload = _receipt_mapping(
            _receipt_value(root, "evidence", field="evidence_receipt"),
            field="evidence_receipt.evidence",
        )
        subject_id = _receipt_text(
            evidence_payload, "subject_id", field="evidence_receipt.evidence"
        )
        instrument_id = _receipt_text(
            evidence_payload, "instrument_id", field="evidence_receipt.evidence"
        )
        appointed_by = _receipt_text(
            evidence_payload, "appointed_by", field="evidence_receipt.evidence"
        )
        effective_date_text = _receipt_text(
            evidence_payload, "effective_date", field="evidence_receipt.evidence"
        )
        effective_date = date.fromisoformat(effective_date_text)
        page_set_digest = _receipt_text(
            evidence_payload, "page_set_digest", field="evidence_receipt.evidence"
        )
        subject_line_number = _receipt_positive_int(
            _receipt_value(evidence_payload, "subject_line_number", field="evidence_receipt.evidence"),
            field="evidence_receipt.evidence.subject_line_number",
        )
        instrument_line_number = _receipt_positive_int(
            _receipt_value(evidence_payload, "instrument_line_number", field="evidence_receipt.evidence"),
            field="evidence_receipt.evidence.instrument_line_number",
        )
        stored_instrument_line_numbers_value = evidence_payload.get(
            "instrument_line_numbers"
        )
        if stored_instrument_line_numbers_value is None:
            instrument_line_numbers = (instrument_line_number,)
        else:
            instrument_line_numbers = _receipt_page_numbers(
                stored_instrument_line_numbers_value,
                field="evidence_receipt.evidence.instrument_line_numbers",
            )
        layout_page_number = _receipt_positive_int(
            _receipt_value(evidence_payload, "layout_page_number", field="evidence_receipt.evidence"),
            field="evidence_receipt.evidence.layout_page_number",
        )
        layout_digest = _receipt_text(
            evidence_payload, "layout_artifact_digest", field="evidence_receipt.evidence"
        )
        stored_subject_witness = _receipt_mapping(
            _receipt_value(evidence_payload, "subject_witness", field="evidence_receipt.evidence"),
            field="evidence_receipt.evidence.subject_witness",
        )
        stored_instrument_binding = _receipt_mapping(
            _receipt_value(evidence_payload, "instrument_binding", field="evidence_receipt.evidence"),
            field="evidence_receipt.evidence.instrument_binding",
        )
    except (UnicodeDecodeError, json.JSONDecodeError, _ExternalPageSetReceiptShapeError, ValueError) as exc:
        residual = Residual(
            kind="japan_external_source_evidence_receipt_malformed",
            reason="stored external-source evidence failed typed schema validation",
            scope=evidence_locator,
            source_unit_id=evidence_locator,
            text=str(exc)[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    if expected_subject_id and subject_id != expected_subject_id:
        residual = Residual(
            kind="japan_external_source_evidence_subject_mismatch",
            reason="stored evidence subject differs from the requested subject",
            scope=evidence_locator,
            source_unit_id=evidence_locator,
            text=f"expected={expected_subject_id}; actual={subject_id}"[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    page_set_result = read_japan_external_source_page_set(
        archive,
        page_set_locator,
        expected_subject_id=subject_id,
    )
    if page_set_result.value is None:
        return StageResult(value=None, residuals=page_set_result.residuals, coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    archived = page_set_result.value
    residuals: list[Residual] = []
    if archived.page_set.digest != page_set_digest:
        residuals.append(Residual(
            kind="japan_external_source_evidence_page_set_digest_mismatch",
            reason="evidence record is bound to a different page-set commitment",
            scope=evidence_locator,
            source_unit_id=evidence_locator,
            text=f"expected={archived.page_set.digest}; actual={page_set_digest}"[:400],
            blocking=True,
        ))
    page = archived.page(layout_page_number)
    if page is None:
        residuals.append(Residual(
            kind="japan_external_source_evidence_page_missing",
            reason="evidence record names no page in the committed page set",
            scope=subject_id,
            source_unit_id=archived.page_set.artifact_id,
            text=str(layout_page_number),
            blocking=True,
        ))
    if residuals:
        return StageResult(value=None, residuals=tuple(residuals), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    if page is None:
        raise AssertionError("invariant violated: page is not None")
    from lawvm.japan.attachment_observation import extract_japan_attachment_layout

    layout_result = extract_japan_attachment_layout(
        page.raw_bytes,
        locator=page.locator,
        page_number=layout_page_number,
        page_index=1,
    )
    if layout_result.value is None:
        return StageResult(value=None, residuals=layout_result.residuals, coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    layout = layout_result.value
    if dict(stored_page_set_projection) != archived.page_set.as_dict():
        residual = Residual(
            kind="japan_external_source_evidence_page_set_projection_mismatch",
            reason="stored page-set projection differs from the recomputed receipt",
            scope=subject_id,
            source_unit_id=page_set_locator,
            text="page-set projection drift"[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    if dict(stored_layout_projection) != layout.as_dict():
        residual = Residual(
            kind="japan_external_source_evidence_layout_projection_mismatch",
            reason="stored layout projection differs from recomputed geometry",
            scope=subject_id,
            source_unit_id=layout.locator,
            text="layout projection drift"[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    if layout.artifact_digest != layout_digest:
        residual = Residual(
            kind="japan_external_source_evidence_layout_digest_mismatch",
            reason="recomputed geometry digest differs from stored evidence",
            scope=subject_id,
            source_unit_id=layout.locator,
            text=f"expected={layout.artifact_digest}; actual={layout_digest}"[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    subject_binding_result = bind_japan_external_source_layout_line(
        archived.page_set, layout, line_number=subject_line_number
    )
    if len(instrument_line_numbers) == 1:
        instrument_binding_result = bind_japan_external_source_layout_line(
            archived.page_set, layout, line_number=instrument_line_number
        )
    else:
        instrument_binding_result = bind_japan_external_source_layout_lines(
            archived.page_set,
            layout,
            line_numbers=instrument_line_numbers,
        )
    if subject_binding_result.value is None or instrument_binding_result.value is None:
        return StageResult(
            value=None,
            residuals=(*subject_binding_result.residuals, *instrument_binding_result.residuals),
            coverage=CoverageCertificate(
                unit="japan_external_source_evidence_read", total=1, residual=1,
                totality_claimed=True,
            ),
        )
    from lawvm.japan.commencement import parse_external_appointing_instrument

    subject_witness = JPExternalSourceSubjectWitness(
        subject_id=subject_id,
        binding=subject_binding_result.value,
        proof_kind="publisher_heading",
    )
    parsed_instrument = parse_external_appointing_instrument(
        archived.page_set,
        instrument_binding_result.value,
        subject_witness=subject_witness,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
    )
    if parsed_instrument.value is None:
        return StageResult(
            value=None,
            residuals=parsed_instrument.residuals,
            coverage=CoverageCertificate(
                unit="japan_external_source_evidence_read", total=1, residual=1,
                totality_claimed=True,
            ),
        )
    if dict(stored_instrument_witness) != parsed_instrument.value.as_dict():
        residual = Residual(
            kind="japan_external_source_evidence_instrument_projection_mismatch",
            reason="stored appointing witness differs from the parsed page span",
            scope=subject_id,
            source_unit_id=instrument_binding_result.value.locator,
            text="appointing witness projection drift"[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    if parsed_instrument.value.effective_date != effective_date:
        residual = Residual(
            kind="japan_external_source_evidence_date_mismatch",
            reason="typed effective date differs from the exact bound instrument phrase",
            scope=subject_id,
            source_unit_id=instrument_binding_result.value.locator,
            text=(
                f"stored={effective_date.isoformat()}; "
                f"parsed={parsed_instrument.value.effective_date.isoformat()}"
            )[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    record_result = build_japan_external_source_evidence_record(
        archived,
        layout,
        subject_binding=subject_binding_result.value,
        instrument_binding=instrument_binding_result.value,
        subject_line_number=subject_line_number,
        instrument_line_number=instrument_line_number,
        instrument_id=instrument_id,
        subject_id=subject_id,
        appointed_by=appointed_by,
        effective_date=effective_date,
    )
    if record_result.value is None:
        return StageResult(value=None, residuals=record_result.residuals, coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    record = record_result.value
    if record.as_dict() != dict(evidence_payload):
        residual = Residual(
            kind="japan_external_source_evidence_projection_mismatch",
            reason="recomputed typed evidence differs from stored evidence projection",
            scope=subject_id,
            source_unit_id=evidence_locator,
            text=(
                f"stored_subject={stored_subject_witness}; "
                f"stored_instrument={stored_instrument_binding}"
            )[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    if record.source_policy_status != source_policy_status:
        residual = Residual(
            kind="japan_external_source_evidence_policy_mismatch",
            reason="evidence source-policy status differs between receipt layers",
            scope=subject_id,
            source_unit_id=evidence_locator,
            text=f"root={source_policy_status}; record={record.source_policy_status}"[:400],
            blocking=True,
        )
        return StageResult(value=None, residuals=(residual,), coverage=CoverageCertificate(
            unit="japan_external_source_evidence_read", total=1, residual=1,
            totality_claimed=True,
        ))
    return StageResult(value=record, coverage=CoverageCertificate(
        unit="japan_external_source_evidence_read", total=1, owned=1,
        totality_claimed=True,
    ))


def bind_japan_external_source_text_span(
    page_set: JPExternalSourcePageSet,
    *,
    page_number: int,
    page_text: str,
    char_start: int,
    char_end: int,
    expected_text: str | None = None,
    extraction_method: str = "external_source.text_layer",
    layout_line_numbers: tuple[int, ...] = (),
) -> StageResult[JPExternalSourceSpanBinding | None]:
    """Bind extracted page text to one complete page-set member.

    This is deliberately a source/evidence operation.  It validates exact
    coordinates and page identity, but it does not classify the text as a
    commencement rule or create a replay operation.
    """

    if not isinstance(page_set, JPExternalSourcePageSet):
        raise TypeError("page_set must be JPExternalSourcePageSet")
    if type(page_number) is not int or page_number < 1:
        raise ValueError("page_number must be positive")
    if type(page_text) is not str:
        raise TypeError("page_text must be text")
    if type(char_start) is not int or type(char_end) is not int:
        raise TypeError("source span character bounds must be integers")
    if type(extraction_method) is not str or not extraction_method.strip():
        raise ValueError("extraction_method must be non-empty text")
    if type(layout_line_numbers) is not tuple:
        raise TypeError("layout_line_numbers must be a tuple")
    if any(type(item) is not int or item < 0 for item in layout_line_numbers):
        raise ValueError("layout_line_numbers must contain non-negative integers")
    if len(set(layout_line_numbers)) != len(layout_line_numbers):
        raise ValueError("layout_line_numbers must be unique")

    residuals: list[Residual] = []
    page = next(
        (candidate for candidate in page_set.pages if candidate.page_number == page_number),
        None,
    )
    if page_set.disposition != "complete":
        residuals.append(
            Residual(
                kind="japan_external_span_page_set_incomplete",
                reason=(
                    "page-local source binding requires a complete ordered page set"
                ),
                scope=page_set.subject_id,
                source_unit_id=page_set.artifact_id,
                text=page_set.detail[:400],
                blocking=True,
            )
        )
    if page is None:
        residuals.append(
            Residual(
                kind="japan_external_span_page_missing",
                reason="requested page number is absent from the page-set evidence",
                scope=page_set.subject_id,
                source_unit_id=page_set.artifact_id,
                text=str(page_number),
                blocking=True,
            )
        )
    bounds_valid = not (
        char_start < 0 or char_end <= char_start or char_end > len(page_text)
    )
    if not bounds_valid:
        residuals.append(
            Residual(
                kind="japan_external_span_bounds_invalid",
                reason="requested text span is outside the extracted page text",
                scope=page_set.subject_id,
                source_unit_id=page.locator if page is not None else page_set.artifact_id,
                char_start=max(char_start, 0),
                char_end=max(char_end, 0),
                text=page_text[:400],
                blocking=True,
            )
        )
    selected_text = page_text[char_start:char_end] if bounds_valid else ""
    if expected_text is not None and bounds_valid and selected_text != expected_text:
        residuals.append(
            Residual(
                kind="japan_external_span_text_mismatch",
                reason="extracted text does not match the expected page-local witness",
                scope=page_set.subject_id,
                source_unit_id=page.locator if page is not None else page_set.artifact_id,
                char_start=char_start,
                char_end=char_end,
                text=selected_text[:400],
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_external_source_spans",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    if page is None:
        raise AssertionError("invariant violated: page is not None")
    if not selected_text:
        raise AssertionError("invariant violated: selected_text")
    binding = JPExternalSourceSpanBinding(
        page_set_digest=page_set.digest,
        page_number=page_number,
        locator=page.locator,
        subject_id=page_set.subject_id,
        page_digest=page.digest,
        extracted_text_digest=content_digest(page_text.encode("utf-8")),
        char_start=char_start,
        char_end=char_end,
        text=selected_text,
        extraction_method=extraction_method,
        layout_line_numbers=layout_line_numbers,
    )
    return StageResult(
        value=binding,
        coverage=CoverageCertificate(
            unit="japan_external_source_spans",
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def bind_japan_external_source_layout_line(
    page_set: JPExternalSourcePageSet,
    layout: "JPAttachmentLayoutObservation",
    *,
    line_number: int,
    expected_text: str | None = None,
) -> StageResult[JPExternalSourceSpanBinding | None]:
    """Bind one geometry-ordered PDF line to its exact publisher page.

    The layout observation is a source-plane carrier.  This adapter only
    checks that its raw-page digest/locator and selected line are the same
    page-set subject already under review, then delegates the character-span
    checks to :func:`bind_japan_external_source_text_span`.  It never turns a
    line into a date or legal effect.
    """

    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation

    if not isinstance(layout, JPAttachmentLayoutObservation):
        raise TypeError("layout must be JPAttachmentLayoutObservation")
    if type(line_number) is not int or line_number < 0:
        raise ValueError("line_number must be a non-negative integer")

    page = next(
        (item for item in page_set.pages if item.page_number == layout.page_number),
        None,
    )
    residuals: list[Residual] = []
    if not layout.complete:
        residuals.append(
            Residual(
                kind="japan_external_layout_incomplete",
                reason="geometry binding requires a complete page layout observation",
                scope=page_set.subject_id,
                source_unit_id=layout.locator,
                text=layout.locator,
                blocking=True,
            )
        )
    if page is None or page.locator != layout.locator or page.digest != layout.artifact_digest:
        residuals.append(
            Residual(
                kind="japan_external_layout_page_identity_mismatch",
                reason=(
                    "geometry observation does not identify the same page locator "
                    "and raw digest as the ordered source set"
                ),
                scope=page_set.subject_id,
                source_unit_id=layout.locator,
                text=(
                    f"layout_locator={layout.locator}; layout_digest={layout.artifact_digest}; "
                    f"page={page!r}"
                )[:400],
                blocking=True,
            )
        )
    matches = tuple(line for line in layout.lines if line.line_number == line_number)
    if len(matches) != 1:
        residuals.append(
            Residual(
                kind="japan_external_layout_line_unresolved",
                reason="geometry observation does not identify exactly one requested line",
                scope=page_set.subject_id,
                source_unit_id=layout.locator,
                text=f"line_number={line_number}; matches={len(matches)}",
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_external_layout_spans",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    line = matches[0]
    return bind_japan_external_source_text_span(
        page_set,
        page_number=layout.page_number,
        page_text=line.text,
        char_start=0,
        char_end=len(line.text),
        expected_text=expected_text,
        extraction_method=line.extraction_method,
    )


def bind_japan_external_source_layout_lines(
    page_set: JPExternalSourcePageSet,
    layout: "JPAttachmentLayoutObservation",
    *,
    line_numbers: tuple[int, ...],
    expected_texts: tuple[str, ...] | None = None,
) -> StageResult[JPExternalSourceSpanBinding | None]:
    """Bind an ordered multi-line geometry span to one publisher page.

    Gazette vertical columns commonly split one legal sentence across adjacent
    geometry lines.  This seam joins only the caller-selected lines in their
    explicit order, records those line numbers on the typed binding, and then
    delegates to the ordinary page-set/digest checks.  It never searches or
    reorders the rest of the page.
    """

    from lawvm.japan.attachment_observation import JPAttachmentLayoutObservation

    if not isinstance(layout, JPAttachmentLayoutObservation):
        raise TypeError("layout must be JPAttachmentLayoutObservation")
    if type(line_numbers) is not tuple or not line_numbers:
        raise ValueError("line_numbers must be a non-empty tuple")
    if any(type(item) is not int or item < 0 for item in line_numbers):
        raise ValueError("line_numbers must contain non-negative integers")
    if len(set(line_numbers)) != len(line_numbers):
        raise ValueError("line_numbers must be unique")
    if expected_texts is not None:
        if type(expected_texts) is not tuple or len(expected_texts) != len(line_numbers):
            raise ValueError("expected_texts must align one-to-one with line_numbers")
        if any(type(item) is not str for item in expected_texts):
            raise TypeError("expected_texts must contain text")

    bindings: list[JPExternalSourceSpanBinding] = []
    residuals: list[Residual] = []
    for index, line_number in enumerate(line_numbers):
        line_result = bind_japan_external_source_layout_line(
            page_set,
            layout,
            line_number=line_number,
            expected_text=(expected_texts[index] if expected_texts is not None else None),
        )
        residuals.extend(line_result.residuals)
        if line_result.value is not None:
            bindings.append(line_result.value)
    if residuals or len(bindings) != len(line_numbers):
        if not residuals:
            residuals.append(
                Residual(
                    kind="japan_external_layout_lines_unresolved",
                    reason="one or more requested geometry lines did not bind",
                    scope=page_set.subject_id,
                    source_unit_id=layout.locator,
                    text=str(line_numbers),
                    blocking=True,
                )
            )
        return StageResult(
            value=None,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_external_layout_spans",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
        )
    joined_text = "".join(binding.text for binding in bindings)
    expected_joined = (
        "".join(expected_texts) if expected_texts is not None else None
    )
    return bind_japan_external_source_text_span(
        page_set,
        page_number=layout.page_number,
        page_text=joined_text,
        char_start=0,
        char_end=len(joined_text),
        expected_text=expected_joined,
        extraction_method=(
            "external_source.geometry_lines.v1:"
            + ",".join(str(number) for number in line_numbers)
        ),
        layout_line_numbers=line_numbers,
    )


def store_japan_external_source(
    archive: JPExternalSourceArchive, fetched: JPExternalSourceFetch
) -> JPExternalSourceStoreReceipt:
    """Store a candidate without overwriting a different source byte stream.

    Callers must hold the Japan single-writer lease before invoking this
    function; read-only readers may remain open concurrently.  Existing
    identical bytes are idempotent; a locator collision with different bytes
    is retained as a typed conflict.
    """

    manifestation = fetched.manifestation
    if manifestation is None or fetched.disposition != "candidate_found":
        digest = content_digest(fetched.raw_bytes) if fetched.raw_bytes else ""
        return JPExternalSourceStoreReceipt(
            locator=fetched.request.locator,
            status="not_stored",
            digest=digest,
            byte_count=len(fetched.raw_bytes),
            detail="source response was not an admissible candidate",
        )

    existing = archive.get(fetched.request.locator)
    if existing is not None:
        existing_digest = content_digest(existing)
        if existing != fetched.raw_bytes:
            return JPExternalSourceStoreReceipt(
                locator=fetched.request.locator,
                status="digest_conflict",
                digest=manifestation.digest,
                byte_count=len(fetched.raw_bytes),
                detail=f"existing_digest={existing_digest}",
            )
        return JPExternalSourceStoreReceipt(
            locator=fetched.request.locator,
            status="already_present",
            digest=manifestation.digest,
            byte_count=len(fetched.raw_bytes),
        )

    archive.store(
        fetched.request.locator,
        fetched.raw_bytes,
        storage_class="source",
        metadata={
            "source_role": fetched.request.role,
            "source_lane": fetched.request.lane,
            "source_url": fetched.request.url,
            "subject_id": fetched.request.subject_id,
            "content_digest": manifestation.digest,
            "replay_authorized": False,
        },
    )
    written = archive.get(fetched.request.locator)
    if written != fetched.raw_bytes:
        return JPExternalSourceStoreReceipt(
            locator=fetched.request.locator,
            status="write_mismatch",
            digest=manifestation.digest,
            byte_count=len(fetched.raw_bytes),
            detail="archive read-back differed from fetched source bytes",
        )
    return JPExternalSourceStoreReceipt(
        locator=fetched.request.locator,
        status="stored",
        digest=manifestation.digest,
        byte_count=len(fetched.raw_bytes),
    )


def _response_projection(response: JapanHttpResponse | None) -> dict[str, object] | None:
    if response is None:
        return None
    return {
        "url": response.url,
        "status_code": response.status_code,
        "content_type": response.content_type,
        "body_digest": response.body_digest,
        "body_preview": response.body_preview,
        "headers": [list(item) for item in response.headers],
        "elapsed_seconds": response.elapsed_seconds,
        "incident_id": response.incident_id,
    }


__all__ = [
    "ExternalSourceDisposition",
    "ExternalSourcePageSetDisposition",
    "ExternalSourceSubjectProofKind",
    "ExternalSourceStoreStatus",
    "JPExternalSourceArchive",
    "JPExternalSourceReader",
    "JPExternalSourceClient",
    "JPExternalSourceFetch",
    "JPExternalSourcePageEvidence",
    "JPExternalSourcePageInput",
    "JPExternalSourcePageSet",
    "JPArchivedExternalSourcePage",
    "JPArchivedExternalSourcePageSet",
    "JPExternalSourceEvidenceRecord",
    "JPExternalSourceRequest",
    "JPExternalSourceSpanBinding",
    "JPExternalSourceSubjectWitness",
    "JPExternalSourceStoreReceipt",
    "assemble_japan_external_source_page_set",
    "bind_japan_external_source_layout_line",
    "bind_japan_external_source_layout_lines",
    "bind_japan_external_source_text_span",
    "build_japan_external_source_evidence_record",
    "fetch_japan_external_source",
    "read_japan_external_source_page_set",
    "read_japan_external_source_evidence_record",
    "store_japan_external_source",
]
