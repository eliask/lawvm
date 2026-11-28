"""Observation-only extraction for Japanese PDF/image attachments.

The e-Gov attachment lane keeps the original ZIP member as the source.  This
module is deliberately a *read-only observation producer*: text extracted from
a PDF and image dimensions are useful for role classification and review, but
they never become amendment operations or replay authority.  A source member
that cannot be opened is represented by a typed residual rather than silently
disappearing from the accounting ledger.
"""

import hashlib
import importlib
import io
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar, Literal

from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
    Residual,
    StageResult,
)

__all__ = [
    "JPAttachmentPageObservation",
    "JPAttachmentTextSpan",
    "JPAttachmentLayoutLine",
    "JPAttachmentLayoutObservation",
    "JPAttachmentObservation",
    "extract_japan_attachment_observation",
    "extract_japan_attachment_layout",
]

_PageStatus = Literal["text", "image_only", "unresolved"]
_AttachmentKind = Literal["pdf", "image", "unknown"]
_LayoutOrientation = Literal["horizontal", "vertical"]


@dataclass(frozen=True, slots=True)
class JPAttachmentLayoutLine:
    """One geometry-ordered PDF text line/column.

    Character bounds are local to ``text``.  Coordinates remain explicit
    source evidence, so a later parser can choose a column/line without
    treating pdfplumber's default whole-page reading order as legal text.
    """

    page_number: int
    line_number: int
    text: str
    char_start: int
    char_end: int
    x0: float
    top: float
    x1: float
    bottom: float
    orientation: _LayoutOrientation
    extraction_method: str = "pdfplumber.words.geometry.v1"

    def __post_init__(self) -> None:
        if self.page_number <= 0 or self.line_number < 0:
            raise ValueError("attachment layout line coordinates are invalid")
        if not self.text.strip():
            raise ValueError("attachment layout line text is required")
        if self.char_start != 0 or self.char_end != len(self.text):
            raise ValueError("layout line character bounds must cover local text")
        if self.orientation not in {"horizontal", "vertical"}:
            raise ValueError("unknown attachment layout orientation")
        for name in ("x0", "top", "x1", "bottom"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"attachment layout {name} must be finite")
        if self.x1 < self.x0 or self.bottom < self.top:
            raise ValueError("attachment layout line bounding box is inverted")
        if not self.extraction_method.strip():
            raise ValueError("attachment layout extraction_method is required")

    def as_dict(self) -> dict[str, object]:
        return {
            "page_number": self.page_number,
            "line_number": self.line_number,
            "text": self.text,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "x0": self.x0,
            "top": self.top,
            "x1": self.x1,
            "bottom": self.bottom,
            "orientation": self.orientation,
            "extraction_method": self.extraction_method,
        }


@dataclass(frozen=True, slots=True)
class JPAttachmentLayoutObservation:
    """Bounded geometry observation for one PDF page; never replay authority."""

    locator: str
    artifact_digest: str
    byte_count: int
    page_number: int
    page_width: float
    page_height: float
    orientation: _LayoutOrientation
    word_count: int
    processed_word_count: int
    omitted_word_count: int
    physical_page_index: int = 1
    lines: tuple[JPAttachmentLayoutLine, ...] = ()
    extraction_method: str = "pdfplumber.words.geometry.v1"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.locator.strip():
            raise ValueError("attachment layout locator is required")
        if len(self.artifact_digest) != 64:
            raise ValueError("attachment layout digest must be SHA-256 hex")
        if self.byte_count < 0 or self.page_number <= 0:
            raise ValueError("attachment layout identity/count fields are invalid")
        if type(self.physical_page_index) is not int or self.physical_page_index <= 0:
            raise ValueError("attachment layout physical_page_index must be positive")
        for name in ("page_width", "page_height"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"attachment layout {name} must be positive and finite")
        if self.orientation not in {"horizontal", "vertical"}:
            raise ValueError("unknown attachment layout orientation")
        for name in ("word_count", "processed_word_count", "omitted_word_count"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"attachment layout {name} must be non-negative")
        if self.processed_word_count + self.omitted_word_count != self.word_count:
            raise ValueError("attachment layout word counts must be conserved")
        lines = tuple(self.lines)
        if not all(isinstance(line, JPAttachmentLayoutLine) for line in lines):
            raise TypeError("attachment layout lines must contain typed lines")
        if any(line.page_number != self.page_number for line in lines):
            raise ValueError("attachment layout line page numbers must match observation")
        object.__setattr__(self, "lines", lines)

    @property
    def complete(self) -> bool:
        return self.word_count > 0 and self.omitted_word_count == 0 and bool(self.lines)

    def as_dict(self) -> dict[str, object]:
        return {
            "locator": self.locator,
            "artifact_digest": self.artifact_digest,
            "byte_count": self.byte_count,
            "page_number": self.page_number,
            "physical_page_index": self.physical_page_index,
            "page_width": self.page_width,
            "page_height": self.page_height,
            "orientation": self.orientation,
            "word_count": self.word_count,
            "processed_word_count": self.processed_word_count,
            "omitted_word_count": self.omitted_word_count,
            "lines": [line.as_dict() for line in self.lines],
            "extraction_method": self.extraction_method,
            "replay_authorized": self.replay_authorized,
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class JPAttachmentTextSpan:
    """One text-layer span, retaining page-local character coordinates."""

    page_number: int
    char_start: int
    char_end: int
    text: str
    extraction_method: str = "pdfplumber.text_layer"

    def __post_init__(self) -> None:
        if self.page_number <= 0:
            raise ValueError("attachment text span page_number must be positive")
        if self.char_start < 0 or self.char_end < self.char_start:
            raise ValueError("attachment text span character bounds are invalid")
        if not isinstance(self.text, str):
            raise TypeError("attachment text span text must be a string")
        if not self.extraction_method.strip():
            raise ValueError("attachment text span extraction_method is required")


@dataclass(frozen=True, slots=True)
class JPAttachmentPageObservation:
    """The loss-aware observation for one PDF page or one image source."""

    page_number: int
    status: _PageStatus
    text: str = ""
    text_spans: tuple[JPAttachmentTextSpan, ...] = ()

    def __post_init__(self) -> None:
        if self.page_number <= 0:
            raise ValueError("attachment page_number must be positive")
        if self.status not in {"text", "image_only", "unresolved"}:
            raise ValueError(f"unknown attachment page status: {self.status!r}")
        if not isinstance(self.text, str):
            raise TypeError("attachment page text must be a string")
        spans = tuple(self.text_spans)
        if not all(isinstance(span, JPAttachmentTextSpan) for span in spans):
            raise TypeError("attachment page text_spans must contain typed spans")
        if self.status == "text" and not self.text.strip():
            raise ValueError("text page observation must carry non-empty text")
        if self.status == "unresolved" and self.text:
            raise ValueError("unresolved page observation cannot carry text")
        object.__setattr__(self, "text_spans", spans)


@dataclass(frozen=True, slots=True)
class JPAttachmentObservation:
    """Source-backed PDF/image observation; never a replay-authorized object."""

    locator: str
    artifact_digest: str
    byte_count: int
    media_type: str
    kind: _AttachmentKind
    page_count: int
    processed_page_count: int
    omitted_page_count: int
    pages: tuple[JPAttachmentPageObservation, ...] = ()
    extraction_method: str = ""
    image_width: int | None = None
    image_height: int | None = None
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not self.locator.strip():
            raise ValueError("attachment observation locator is required")
        if len(self.artifact_digest) != 64:
            raise ValueError("attachment observation digest must be a SHA-256 hex digest")
        if self.byte_count < 0:
            raise ValueError("attachment observation byte_count must be non-negative")
        if self.kind not in {"pdf", "image", "unknown"}:
            raise ValueError(f"unknown attachment observation kind: {self.kind!r}")
        for field_name in ("page_count", "processed_page_count", "omitted_page_count"):
            value = getattr(self, field_name)
            if value < 0:
                raise ValueError(f"attachment observation {field_name} must be non-negative")
        pages = tuple(self.pages)
        if len(pages) != self.processed_page_count:
            raise ValueError("processed_page_count must equal the number of page observations")
        if self.page_count != self.processed_page_count + self.omitted_page_count:
            raise ValueError("attachment page counts must conserve processed and omitted pages")
        if self.image_width is not None and self.image_width <= 0:
            raise ValueError("attachment image_width must be positive when supplied")
        if self.image_height is not None and self.image_height <= 0:
            raise ValueError("attachment image_height must be positive when supplied")
        object.__setattr__(self, "pages", pages)

    @property
    def complete(self) -> bool:
        """Whether every page was observed without an unresolved extraction."""

        return self.page_count > 0 and self.omitted_page_count == 0 and all(
            page.status != "unresolved" for page in self.pages
        )

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-safe passive projection for dossiers/review tools."""

        return {
            "locator": self.locator,
            "artifact_digest": self.artifact_digest,
            "byte_count": self.byte_count,
            "media_type": self.media_type,
            "kind": self.kind,
            "page_count": self.page_count,
            "processed_page_count": self.processed_page_count,
            "omitted_page_count": self.omitted_page_count,
            "pages": [
                {
                    "page_number": page.page_number,
                    "status": page.status,
                    "text": page.text,
                    "text_spans": [
                        {
                            "page_number": span.page_number,
                            "char_start": span.char_start,
                            "char_end": span.char_end,
                            "text": span.text,
                            "extraction_method": span.extraction_method,
                        }
                        for span in page.text_spans
                    ],
                }
                for page in self.pages
            ],
            "extraction_method": self.extraction_method,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "replay_authorized": self.replay_authorized,
            "complete": self.complete,
        }


def extract_japan_attachment_observation(
    raw: bytes,
    *,
    locator: str,
    media_type: str | None = None,
    max_pages: int = 5_000,
    max_text_chars: int = 1_000_000,
) -> StageResult[JPAttachmentObservation]:
    """Extract a bounded, non-authorizing observation from one attachment.

    ``pdfplumber`` and Pillow are optional adapters.  Their absence, malformed
    input, and page limits all stay visible in ``StageResult.residuals``.  The
    source witness is emitted even when extraction fails, so a reviewer can
    distinguish an unavailable parser from a missing source member.
    """

    if not locator.strip():
        raise ValueError("attachment locator is required")
    if max_pages <= 0:
        raise ValueError("max_pages must be positive")
    if max_text_chars <= 0:
        raise ValueError("max_text_chars must be positive")
    if not isinstance(raw, bytes):
        raise TypeError("attachment raw source must be bytes")

    digest = hashlib.sha256(raw).hexdigest()
    witness = SourceWitness(
        source_role="egov_attachment_member",
        source_unit_id=locator,
        locator=locator,
        source_lane="egov_attachment_member",
        digest=DigestWitness(digest_algorithm="sha256", digest=digest),
    )
    evidence = EvidenceBundle(witnesses=(witness,))

    if not raw:
        return _failed_result(
            locator=locator,
            digest=digest,
            raw_size=0,
            media_type=media_type or "",
            kind="unknown",
            evidence=evidence,
            residual=Residual(
                kind="japan_attachment_empty_source",
                reason="attachment member contains zero bytes",
                scope=locator,
                source_unit_id=locator,
                blocking=True,
            ),
        )

    resolved_media_type, kind = _classify_media_type(raw, media_type, locator)
    if kind == "pdf":
        return _extract_pdf(
            raw,
            locator=locator,
            digest=digest,
            media_type=resolved_media_type,
            max_pages=max_pages,
            max_text_chars=max_text_chars,
            evidence=evidence,
        )
    if kind == "image":
        return _extract_image(
            raw,
            locator=locator,
            digest=digest,
            media_type=resolved_media_type,
            evidence=evidence,
        )
    return _failed_result(
        locator=locator,
        digest=digest,
        raw_size=len(raw),
        media_type=resolved_media_type,
        kind="unknown",
        evidence=evidence,
        residual=Residual(
            kind="japan_attachment_media_type_unresolved",
            reason=(
                "attachment bytes are not a supported PDF/image member and no "
                "authoritative media type identifies an extractor"
            ),
            scope=locator,
            source_unit_id=locator,
            text=raw[:400].decode("latin-1", errors="replace"),
            blocking=True,
        ),
    )


@dataclass(frozen=True, slots=True)
class _LayoutWord:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float


def extract_japan_attachment_layout(
    raw: bytes,
    *,
    locator: str,
    page_number: int = 1,
    page_index: int | None = None,
    max_words: int = 50_000,
    coordinate_tolerance: float = 2.0,
) -> StageResult[JPAttachmentLayoutObservation]:
    """Observe one PDF page in geometry order without assigning legal meaning.

    ``pdfplumber.extract_text`` can interleave columns and vertical Japanese
    writing.  This bounded adapter retains word boxes and reconstructs either
    horizontal lines or vertical columns using explicit coordinates.  It is a
    source/layout observation only; callers still need a typed parser and
    exact source-subject admission before any temporal or replay use.  The
    ``page_number`` is the publisher/source-page identity carried by the
    observation.  ``page_index`` selects the physical PDF page when a
    one-page attachment member has a non-one publisher page label.
    """

    if not locator.strip():
        raise ValueError("attachment layout locator is required")
    if type(page_number) is not int or page_number <= 0:
        raise ValueError("attachment layout page_number must be positive")
    if page_index is None:
        page_index = page_number
    if type(page_index) is not int or page_index <= 0:
        raise ValueError("attachment layout page_index must be positive")
    if type(max_words) is not int or max_words <= 0:
        raise ValueError("attachment layout max_words must be positive")
    if not isinstance(coordinate_tolerance, (int, float)) or (
        not math.isfinite(coordinate_tolerance) or coordinate_tolerance <= 0
    ):
        raise ValueError("attachment layout coordinate_tolerance must be positive")
    if not isinstance(raw, bytes):
        raise TypeError("attachment layout raw source must be bytes")

    digest = hashlib.sha256(raw).hexdigest()
    witness = SourceWitness(
        source_role="egov_attachment_member",
        source_unit_id=locator,
        locator=locator,
        source_lane="egov_attachment_member",
        digest=DigestWitness(digest_algorithm="sha256", digest=digest),
    )
    evidence = EvidenceBundle(witnesses=(witness,))

    def failed(
        residual: Residual,
        *,
        page_width: float = 1.0,
        page_height: float = 1.0,
    ) -> StageResult[JPAttachmentLayoutObservation]:
        return StageResult(
            value=JPAttachmentLayoutObservation(
                locator=locator,
                artifact_digest=digest,
                byte_count=len(raw),
                page_number=page_number,
                physical_page_index=page_index,
                page_width=page_width,
                page_height=page_height,
                orientation="horizontal",
                word_count=0,
                processed_word_count=0,
                omitted_word_count=0,
                extraction_method="unresolved",
            ),
            residuals=(residual,),
            coverage=CoverageCertificate(
                unit="japan_attachment_layout_words",
                total=1,
                residual=1,
                totality_claimed=True,
            ),
            evidence=evidence,
        )

    if not raw:
        return failed(
            Residual(
                kind="japan_attachment_layout_empty_source",
                reason="layout observation received an empty PDF source",
                scope=locator,
                source_unit_id=locator,
                blocking=True,
            )
        )
    media_type, kind = _classify_media_type(raw, "application/pdf", locator)
    if kind != "pdf":
        return failed(
            Residual(
                kind="japan_attachment_layout_not_pdf",
                reason=f"geometry layout requires a PDF source, got {media_type}",
                scope=locator,
                source_unit_id=locator,
                text=raw[:400].decode("latin-1", errors="replace"),
                blocking=True,
            )
        )
    try:
        pdfplumber = importlib.import_module("pdfplumber")
    except ModuleNotFoundError:
        return failed(
            Residual(
                kind="japan_attachment_layout_extractor_unavailable",
                reason="optional pdfplumber dependency is not installed",
                scope=locator,
                source_unit_id=locator,
                blocking=True,
            )
        )
    try:
        document = pdfplumber.open(io.BytesIO(raw))
    except Exception as exc:  # lawvm-failloud: optional parser boundary is typed below
        return failed(
            Residual(
                kind="japan_attachment_layout_parse_failed",
                reason=f"pdfplumber could not open the source: {type(exc).__name__}: {exc}",
                scope=locator,
                source_unit_id=locator,
                text=raw[:400].decode("latin-1", errors="replace"),
                blocking=True,
            )
        )

    document_closed = False

    def close_document() -> Residual | None:
        nonlocal document_closed
        if document_closed:
            return None
        document_closed = True
        try:
            document.close()
        except Exception as exc:  # lawvm-failloud: parser cleanup is a typed residual
            return Residual(
                kind="japan_attachment_layout_close_failed",
                reason=(
                    "pdfplumber failed while closing the source: "
                    f"{type(exc).__name__}: {exc}"
                ),
                scope=locator,
                source_unit_id=locator,
                blocking=True,
            )
        return None

    def failed_after_open(
        residual: Residual,
        *,
        page_width: float = 1.0,
        page_height: float = 1.0,
        extra_residuals: tuple[Residual, ...] = (),
    ) -> StageResult[JPAttachmentLayoutObservation]:
        result = failed(
            residual,
            page_width=page_width,
            page_height=page_height,
        )
        close_residual = close_document()
        all_residuals = (residual, *extra_residuals)
        if close_residual is not None:
            all_residuals = (*all_residuals, close_residual)
        if len(all_residuals) == 1:
            return result
        return StageResult(
            value=result.value,
            evidence=evidence,
            residuals=all_residuals,
            coverage=CoverageCertificate(
                unit="japan_attachment_layout_words",
                total=len(all_residuals),
                residual=len(all_residuals),
                totality_claimed=True,
            ),
        )

    residuals: list[Residual] = []
    try:
        try:
            pages = tuple(document.pages)
        except Exception as exc:  # lawvm-failloud: page inventory is typed below
            residuals.append(
                Residual(
                    kind="japan_attachment_layout_page_inventory_failed",
                    reason=(
                        "pdfplumber could not enumerate PDF pages: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                )
            )
            pages = ()
        if page_index > len(pages):
            return failed_after_open(
                Residual(
                    kind="japan_attachment_layout_page_missing",
                    reason=(
                        f"requested physical page {page_index} is absent from the "
                        f"{len(pages)}-page PDF"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=str(page_index),
                    blocking=True,
                ),
                extra_residuals=tuple(residuals),
            )
        page = pages[page_index - 1]
        try:
            candidate_width = float(page.width)
            candidate_height = float(page.height)
            if (
                not math.isfinite(candidate_width)
                or not math.isfinite(candidate_height)
                or candidate_width <= 0
                or candidate_height <= 0
            ):
                raise ValueError("PDF page dimensions must be positive and finite")
            page_width = candidate_width
            page_height = candidate_height
        except (AttributeError, TypeError, ValueError) as exc:
            page_width = page_height = 1.0
            residuals.append(
                Residual(
                    kind="japan_attachment_layout_page_geometry_unresolved",
                    reason=f"PDF page dimensions are unavailable: {type(exc).__name__}: {exc}",
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                )
            )
        try:
            raw_words = tuple(
                page.extract_words(
                    x_tolerance=1,
                    y_tolerance=3,
                    keep_blank_chars=False,
                )
            )
        except Exception as exc:  # lawvm-failloud: word extraction is typed below
            return failed_after_open(
                Residual(
                    kind="japan_attachment_layout_word_extract_failed",
                    reason=(
                        f"pdfplumber failed to extract word boxes: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                ),
                page_width=page_width,
                page_height=page_height,
                extra_residuals=tuple(residuals),
            )
        word_scope_capped = len(raw_words) > max_words
        scoped_words = raw_words[:max_words]
        if word_scope_capped:
            residuals.append(
                Residual(
                    kind="japan_attachment_layout_word_scope_capped",
                    reason=(
                        f"PDF page has {len(raw_words)} words but the bounded "
                        f"layout limit is {max_words}"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    char_start=max_words,
                    char_end=len(raw_words),
                    blocking=True,
                )
            )
        words: list[_LayoutWord] = []
        malformed = 0
        for index, candidate in enumerate(scoped_words):
            if not isinstance(candidate, Mapping):
                malformed += 1
                residuals.append(
                    Residual(
                        kind="japan_attachment_layout_word_unresolved",
                        reason="pdfplumber returned a non-mapping word record",
                        scope=locator,
                        source_unit_id=locator,
                        char_start=index,
                        char_end=index + 1,
                        text=repr(candidate)[:400],
                        blocking=True,
                    )
                )
                continue
            text = candidate.get("text")
            values = tuple(
                _finite_layout_coordinate(candidate.get(name))
                for name in ("x0", "top", "x1", "bottom")
            )
            if type(text) is not str or not text or any(value is None for value in values):
                malformed += 1
                residuals.append(
                    Residual(
                        kind="japan_attachment_layout_word_unresolved",
                        reason="pdfplumber word record lacks typed text/coordinates",
                        scope=locator,
                        source_unit_id=locator,
                        char_start=index,
                        char_end=index + 1,
                        text=repr(dict(candidate))[:400],
                        blocking=True,
                    )
                )
                continue
            x0, top, x1, bottom = values
            if x0 is None:
                raise AssertionError("invariant violated: x0 is not None")
            if top is None:
                raise AssertionError("invariant violated: top is not None")
            if x1 is None:
                raise AssertionError("invariant violated: x1 is not None")
            if bottom is None:
                raise AssertionError("invariant violated: bottom is not None")
            if x1 < x0 or bottom < top:
                malformed += 1
                residuals.append(
                    Residual(
                        kind="japan_attachment_layout_word_bounds_invalid",
                        reason="pdfplumber word bounding box is inverted",
                        scope=locator,
                        source_unit_id=locator,
                        char_start=index,
                        char_end=index + 1,
                        text=text[:400],
                        blocking=True,
                    )
                )
                continue
            words.append(_LayoutWord(text=text, x0=x0, top=top, x1=x1, bottom=bottom))
        if not words:
            residuals.append(
                Residual(
                    kind="japan_attachment_layout_words_missing",
                    reason="the bounded PDF page yielded no valid text-layer words",
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                )
            )
            observation = JPAttachmentLayoutObservation(
                locator=locator,
                artifact_digest=digest,
                byte_count=len(raw),
                page_number=page_number,
                physical_page_index=page_index,
                page_width=max(page_width, 1.0),
                page_height=max(page_height, 1.0),
                orientation="horizontal",
                word_count=len(raw_words),
                processed_word_count=0,
                omitted_word_count=len(raw_words),
                extraction_method="pdfplumber.words.geometry.v1",
            )
            close_residual = close_document()
            if close_residual is not None:
                residuals.append(close_residual)
            total = max(len(raw_words), 1)
            return StageResult(
                value=observation,
                residuals=tuple(residuals),
                coverage=CoverageCertificate(
                    unit="japan_attachment_layout_words",
                    total=total,
                    residual=total,
                    totality_claimed=True,
                ),
                evidence=evidence,
            )
        x_groups = _cluster_layout_words(words, axis="x0", tolerance=float(coordinate_tolerance))
        top_groups = _cluster_layout_words(words, axis="top", tolerance=float(coordinate_tolerance))
        max_x_group = max(len(group) for group in x_groups)
        max_top_group = max(len(group) for group in top_groups)
        orientation: _LayoutOrientation = (
            "vertical" if max_x_group >= 3 and max_x_group >= max_top_group else "horizontal"
        )
        groups = x_groups if orientation == "vertical" else top_groups
        if orientation == "vertical":
            split_groups: list[list[_LayoutWord]] = []
            for group in groups:
                split_groups.extend(
                    _split_vertical_layout_group(
                        group,
                        tolerance=float(coordinate_tolerance),
                    )
                )
            groups = split_groups
        if orientation == "vertical":
            groups.sort(key=lambda group: -sum(word.x0 for word in group) / len(group))
        else:
            groups.sort(key=lambda group: sum(word.top for word in group) / len(group))
        lines: list[JPAttachmentLayoutLine] = []
        for line_number, group in enumerate(groups):
            ordered = (
                sorted(group, key=lambda word: word.top)
                if orientation == "vertical"
                else sorted(group, key=lambda word: (word.x0, word.top))
            )
            line_text = (
                "".join(word.text for word in ordered)
                if orientation == "vertical"
                else " ".join(word.text for word in ordered)
            )
            lines.append(
                JPAttachmentLayoutLine(
                    page_number=page_number,
                    line_number=line_number,
                    text=line_text,
                    char_start=0,
                    char_end=len(line_text),
                    x0=min(word.x0 for word in group),
                    top=min(word.top for word in group),
                    x1=max(word.x1 for word in group),
                    bottom=max(word.bottom for word in group),
                    orientation=orientation,
                )
            )
        if malformed:
            residuals.append(
                Residual(
                    kind="japan_attachment_layout_word_records_partial",
                    reason=f"{malformed} bounded word records were not usable",
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                )
            )
        observation = JPAttachmentLayoutObservation(
            locator=locator,
            artifact_digest=digest,
            byte_count=len(raw),
            page_number=page_number,
            physical_page_index=page_index,
            page_width=max(page_width, 1.0),
            page_height=max(page_height, 1.0),
            orientation=orientation,
            word_count=len(raw_words),
            processed_word_count=len(words),
            omitted_word_count=len(raw_words) - len(words),
            lines=tuple(lines),
        )
        close_residual = close_document()
        if close_residual is not None:
            residuals.append(close_residual)
        residual_count = observation.omitted_word_count
        if residuals and residual_count == 0:
            residual_count = 1
        total = max(observation.word_count, 1) + (
            1 if residuals and observation.omitted_word_count == 0 else 0
        )
        return StageResult(
            value=observation,
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_attachment_layout_words",
                total=total,
                owned=observation.processed_word_count,
                residual=residual_count,
                totality_claimed=True,
            ),
            evidence=evidence,
        )
    finally:
        # Early returns close through ``failed_after_open`` or the two result
        # builders above.  Keep an idempotent fallback for unexpected parser
        # exceptions; it preserves the cleanup boundary without hiding them.
        close_document()


def _cluster_layout_words(
    words: list[_LayoutWord], *, axis: Literal["x0", "top"], tolerance: float
) -> list[list[_LayoutWord]]:
    ordered = sorted(words, key=lambda word: getattr(word, axis))
    groups: list[list[_LayoutWord]] = []
    for word in ordered:
        coordinate = getattr(word, axis)
        if not groups:
            groups.append([word])
            continue
        anchor = getattr(groups[-1][0], axis)
        if abs(coordinate - anchor) <= tolerance:
            groups[-1].append(word)
        else:
            groups.append([word])
    return groups


def _split_vertical_layout_group(
    group: list[_LayoutWord], *, tolerance: float
) -> list[list[_LayoutWord]]:
    """Split one x-column at source-visible paragraph/column gaps."""

    ordered = sorted(group, key=lambda word: word.top)
    if not ordered:
        return []
    chunks: list[list[_LayoutWord]] = [[ordered[0]]]
    for word in ordered[1:]:
        previous = chunks[-1][-1]
        previous_height = previous.bottom - previous.top
        current_height = word.bottom - word.top
        gap = word.top - previous.bottom
        gap_limit = max(tolerance * 2.0, max(previous_height, current_height) * 1.5)
        if gap > gap_limit:
            chunks.append([word])
        else:
            chunks[-1].append(word)
    return chunks


def _finite_layout_coordinate(value: object) -> float | None:
    """Validate one optional pdfplumber coordinate at the adapter boundary."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    coordinate = float(value)
    return coordinate if math.isfinite(coordinate) else None


def _classify_media_type(
    raw: bytes, media_type: str | None, locator: str
) -> tuple[str, _AttachmentKind]:
    supplied = (media_type or "").split(";", 1)[0].strip().casefold()
    suffix = locator.rsplit("/", 1)[-1].casefold().rsplit(".", 1)[-1]
    if supplied == "application/pdf" or raw.startswith(b"%PDF-") or suffix == "pdf":
        return "application/pdf", "pdf"
    if supplied.startswith("image/"):
        return supplied, "image"
    if raw.startswith(b"\xff\xd8\xff") or raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/unknown", "image"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", "image"
    if raw.startswith(b"II*\x00") or raw.startswith(b"MM\x00*"):
        return "image/tiff", "image"
    return supplied or "application/octet-stream", "unknown"


def _extract_pdf(
    raw: bytes,
    *,
    locator: str,
    digest: str,
    media_type: str,
    max_pages: int,
    max_text_chars: int,
    evidence: EvidenceBundle,
) -> StageResult[JPAttachmentObservation]:
    try:
        pdfplumber = importlib.import_module("pdfplumber")
    except ModuleNotFoundError:
        return _failed_result(
            locator=locator,
            digest=digest,
            raw_size=len(raw),
            media_type=media_type,
            kind="pdf",
            evidence=evidence,
            residual=Residual(
                kind="japan_attachment_pdf_extractor_unavailable",
                reason="optional pdfplumber dependency is not installed",
                scope=locator,
                source_unit_id=locator,
                blocking=True,
            ),
        )

    try:
        document = pdfplumber.open(io.BytesIO(raw))
    except Exception as exc:  # lawvm-failloud: optional parser boundary is typed below
        return _failed_result(
            locator=locator,
            digest=digest,
            raw_size=len(raw),
            media_type=media_type,
            kind="pdf",
            evidence=evidence,
            residual=Residual(
                kind="japan_attachment_pdf_parse_failed",
                reason=f"pdfplumber could not open the source: {type(exc).__name__}: {exc}",
                scope=locator,
                source_unit_id=locator,
                text=raw[:400].decode("latin-1", errors="replace"),
                blocking=True,
            ),
        )

    pages: list[JPAttachmentPageObservation] = []
    residuals: list[Residual] = []
    page_count = 0
    try:
        try:
            all_pages = tuple(document.pages)
        except Exception as exc:  # lawvm-failloud: page inventory is typed below
            residuals.append(
                Residual(
                    kind="japan_attachment_pdf_page_inventory_failed",
                    reason=(
                        "pdfplumber could not enumerate the PDF pages: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=raw[:400].decode("latin-1", errors="replace"),
                    blocking=True,
                )
            )
            all_pages = ()
        page_count = len(all_pages)
        selected_pages = all_pages[:max_pages]
        remaining_text_chars = max_text_chars
        for page_number, page in enumerate(selected_pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception as exc:  # lawvm-failloud: one page remains a typed residual
                pages.append(
                    JPAttachmentPageObservation(page_number=page_number, status="unresolved")
                )
                residuals.append(
                    Residual(
                        kind="japan_attachment_pdf_page_extract_failed",
                        reason=(
                            f"pdfplumber failed on page {page_number}: "
                            f"{type(exc).__name__}: {exc}"
                        ),
                        scope=locator,
                        source_unit_id=locator,
                        char_start=page_number - 1,
                        char_end=page_number,
                        blocking=True,
                    )
                )
                continue
            text_scope_capped = len(text) > remaining_text_chars
            if text_scope_capped:
                residuals.append(
                    Residual(
                        kind="japan_attachment_pdf_text_scope_capped",
                        reason=(
                            f"page {page_number} text exceeds the configured "
                            f"{max_text_chars} character document observation limit"
                        ),
                        scope=locator,
                        source_unit_id=locator,
                        char_start=remaining_text_chars,
                        char_end=len(text),
                        text=text[remaining_text_chars : remaining_text_chars + 400],
                        blocking=True,
                    )
                )
                text = text[:remaining_text_chars]
                remaining_text_chars = 0
            else:
                remaining_text_chars -= len(text)
            if text_scope_capped:
                pages.append(
                    JPAttachmentPageObservation(
                        page_number=page_number,
                        status="unresolved",
                    )
                )
            elif text.strip():
                pages.append(
                    JPAttachmentPageObservation(
                        page_number=page_number,
                        status="text",
                        text=text,
                        text_spans=(
                            JPAttachmentTextSpan(
                                page_number=page_number,
                                char_start=0,
                                char_end=len(text),
                                text=text,
                            ),
                        ),
                    )
                )
            else:
                pages.append(
                    JPAttachmentPageObservation(
                        page_number=page_number,
                        status="image_only",
                    )
                )
        omitted = page_count - len(pages)
        if omitted:
            residuals.append(
                Residual(
                    kind="japan_attachment_pdf_page_scope_capped",
                    reason=(
                        f"PDF has {page_count} pages but only {max_pages} were "
                        "examined by this bounded observation"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    char_start=len(pages),
                    char_end=page_count,
                    blocking=True,
                )
            )
    finally:
        try:
            document.close()
        except Exception as exc:  # lawvm-failloud: parser cleanup is a typed residual
            residuals.append(
                Residual(
                    kind="japan_attachment_pdf_close_failed",
                    reason=(
                        "pdfplumber failed while closing the source: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                )
            )

    observation = JPAttachmentObservation(
        locator=locator,
        artifact_digest=digest,
        byte_count=len(raw),
        media_type=media_type,
        kind="pdf",
        page_count=page_count,
        processed_page_count=len(pages),
        omitted_page_count=page_count - len(pages),
        pages=tuple(pages),
        extraction_method="pdfplumber.text_layer",
    )
    return _stage_result(observation, evidence=evidence, residuals=tuple(residuals))


def _extract_image(
    raw: bytes,
    *,
    locator: str,
    digest: str,
    media_type: str,
    evidence: EvidenceBundle,
) -> StageResult[JPAttachmentObservation]:
    try:
        pillow = importlib.import_module("PIL.Image")
    except ModuleNotFoundError:
        return _failed_result(
            locator=locator,
            digest=digest,
            raw_size=len(raw),
            media_type=media_type,
            kind="image",
            evidence=evidence,
            residual=Residual(
                kind="japan_attachment_image_extractor_unavailable",
                reason="optional Pillow dependency is not installed",
                scope=locator,
                source_unit_id=locator,
                blocking=True,
            ),
        )

    try:
        with pillow.open(io.BytesIO(raw)) as image:
            width, height = image.size
    except Exception as exc:  # lawvm-failloud: image decoder boundary is typed below
        return _failed_result(
            locator=locator,
            digest=digest,
            raw_size=len(raw),
            media_type=media_type,
            kind="image",
            evidence=evidence,
            residual=Residual(
                kind="japan_attachment_image_parse_failed",
                reason=f"Pillow could not open the source: {type(exc).__name__}: {exc}",
                scope=locator,
                source_unit_id=locator,
                text=raw[:400].decode("latin-1", errors="replace"),
                blocking=True,
            ),
        )

    observation = JPAttachmentObservation(
        locator=locator,
        artifact_digest=digest,
        byte_count=len(raw),
        media_type=media_type,
        kind="image",
        page_count=1,
        processed_page_count=1,
        omitted_page_count=0,
        pages=(JPAttachmentPageObservation(page_number=1, status="image_only"),),
        extraction_method="source_image_no_ocr",
        image_width=width,
        image_height=height,
    )
    return _stage_result(observation, evidence=evidence, residuals=())


def _stage_result(
    observation: JPAttachmentObservation,
    *,
    evidence: EvidenceBundle,
    residuals: tuple[Residual, ...],
) -> StageResult[JPAttachmentObservation]:
    owned = sum(page.status != "unresolved" for page in observation.pages)
    residual_count = observation.omitted_page_count + sum(
        page.status == "unresolved" for page in observation.pages
    )
    if observation.page_count == 0:
        owned = 0
        residual_count = 1
        total = 1
    else:
        total = observation.page_count
    return StageResult(
        value=observation,
        evidence=evidence,
        residuals=residuals,
        coverage=CoverageCertificate(
            unit="japan_attachment_pages",
            total=total,
            owned=owned,
            residual=residual_count,
        ),
        authority=AuthoritySurface(),
    )


def _failed_result(
    *,
    locator: str,
    digest: str,
    raw_size: int,
    media_type: str,
    kind: _AttachmentKind,
    evidence: EvidenceBundle,
    residual: Residual,
) -> StageResult[JPAttachmentObservation]:
    observation = JPAttachmentObservation(
        locator=locator,
        artifact_digest=digest,
        byte_count=raw_size,
        media_type=media_type,
        kind=kind,
        page_count=0,
        processed_page_count=0,
        omitted_page_count=0,
        extraction_method="unresolved",
    )
    return _stage_result(observation, evidence=evidence, residuals=(residual,))
