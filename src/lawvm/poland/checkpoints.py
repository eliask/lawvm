"""Official consolidated-text checkpoint candidate index for Poland.

The index is a discovery/evidence account.  It identifies notices linked by
ELI as ``Tekst jednolity dla aktu`` and preserves the legal-status date and
expected source locators.  Parsing the notice preamble and admitting a
checkpoint for comparison are later, typed steps; neither is replay authority.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from typing import Protocol, cast
from collections.abc import Sequence
from urllib.parse import quote

from lxml import etree, html as lxml_html

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.substrate.canonical_json import JsonValue


POLAND_CHECKPOINT_SCHEMA = "lawvm.poland.consolidated_checkpoint_index.v1"
_DETAIL_RE = re.compile(r"^https://api\.sejm\.gov\.pl/eli/acts/[A-Z][A-Z0-9_-]*/[0-9]{4}/[0-9]+$")
_CHECKPOINT_CATEGORY = "Tekst jednolity dla aktu"
_PREAMBLE_INCORPORATION_RE = re.compile(
    r"z\s+uwzgl[eę]dnieniem\s+zmian\s+wprowadzonych", re.IGNORECASE
)
_PREAMBLE_EXCLUSION_RE = re.compile(r"nie\s+obejmuje", re.IGNORECASE)
_EXCLUDED_PROVISION_RE = re.compile(
    r"(?:\d{1,3}\)\s*)?(?:art\.|§)\s*[0-9]{1,4}[a-z]?"
    r"(?:\s+(?:ust\.|pkt|lit\.)\s*[0-9]{1,4}[a-z]?)?",
    re.IGNORECASE,
)
_PREAMBLE_ELI_ID_RE = compile_classifier_regex(
    r"\b(?P<publisher>[A-Z]{2,4})/(?P<year>[0-9]{4})/(?P<position>[0-9]{1,6})\b",
    classifier_id="pl.checkpoint.preamble_publication_id",
)
_PREAMBLE_DU_CITATION_RE = compile_classifier_regex(
    r"Dz\.[ ]{0,4}U\.[ ]{0,8}z?[ ]{0,4}(?P<year>[0-9]{4})[ ]{0,4}r?\.?"
    r"[ ]{0,8}poz\.?[ ]{0,8}(?P<position>[0-9]{1,6})",
    re.IGNORECASE,
    classifier_id="pl.checkpoint.preamble_du_citation",
)


class PLCheckpointDisposition(StrEnum):
    CANDIDATE_PENDING_PREAMBLE = "candidate_pending_preamble"
    MISSING_LEGAL_STATUS_DATE = "missing_legal_status_date"
    TARGET_ABSENT = "target_absent_from_archive"


class PLCheckpointPreambleStatus(StrEnum):
    PARSED = "parsed"
    MISSING = "preamble_missing"
    RESIDUAL = "preamble_residual"


class PLCheckpointAttachmentDisposition(StrEnum):
    """Source-attachment admission result; never replay authority."""

    ATTACHED = "attached"
    PARTIAL = "partial"
    BLOCKED = "blocked"


class PLCheckpointNoticeHtmlLane(StrEnum):
    """Explicit notice-HTML acquisition lane used by the loader."""

    ELI_WEB = "eli_web"
    API_TEXT = "api_text"
    API_TEXT_H = "api_text_h"


class PLCheckpointArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...


def parse_poland_checkpoint_preamble(
    text: str,
    candidate: PLConsolidatedCheckpointCandidate,
    *,
    known_amenders: Sequence[str] = (),
) -> PLConsolidatedCheckpoint:
    """Parse only the explicit inclusion/exclusion statements of a notice.

    The function does not infer an amendment from a title or from a metadata
    relation.  If the notice does not expose one of the two source phrases, it
    returns a residual with the complete bounded source snippet.
    """

    if not isinstance(text, str):
        raise TypeError("checkpoint preamble text must be a string")
    normalized = " ".join(text.split())
    inclusion = _PREAMBLE_INCORPORATION_RE.search(normalized)
    exclusion = _PREAMBLE_EXCLUSION_RE.search(normalized)
    if inclusion is None and exclusion is None:
        return PLConsolidatedCheckpoint(
            candidate=candidate,
            preamble_text=normalized[:4000],
            preamble_status=PLCheckpointPreambleStatus.RESIDUAL,
            incorporated_amenders=(),
            preamble_publication_ids=(),
            excluded_source_provisions=(),
            source_span=None,
            rule_id="POLAND.CHECKPOINT.PREAMBLE_MARKER_MISSING",
            residual_reason=(
                "notice text has no explicit consolidated inclusion/exclusion marker; "
                f"source={normalized[:400]!r}"
            ),
        )
    marker_starts = [match.start() for match in (inclusion, exclusion) if match is not None]
    start = min(marker_starts)
    exclusion_text = normalized[exclusion.start() :] if exclusion is not None else ""
    excluded = tuple(
        dict.fromkeys(
            match.group(0).strip()
            for match in _EXCLUDED_PROVISION_RE.finditer(exclusion_text)
        )
    )
    preamble_publication_ids: list[str] = []
    for match in _PREAMBLE_ELI_ID_RE.finditer(normalized):
        publisher = match.group("publisher")
        year = match.group("year")
        position = match.group("position")
        if publisher is None or year is None or position is None:
            continue
        raw_id = f"{publisher}/{year}/{position}"
        try:
            publication = PLPublicationRef.parse(raw_id)
        except ValueError:
            continue
        if publication.canonical not in preamble_publication_ids:
            preamble_publication_ids.append(publication.canonical)
    for match in _PREAMBLE_DU_CITATION_RE.finditer(normalized):
        year = match.group("year")
        position = match.group("position")
        if year is None or position is None:
            continue
        try:
            publication = PLPublicationRef.from_components(
                publisher="DU",
                year=int(year),
                position=int(position),
            )
        except ValueError:
            continue
        if publication.canonical not in preamble_publication_ids:
            preamble_publication_ids.append(publication.canonical)
    return PLConsolidatedCheckpoint(
        candidate=candidate,
        preamble_text=normalized[:4000],
        preamble_status=PLCheckpointPreambleStatus.PARSED,
        incorporated_amenders=tuple(dict.fromkeys(known_amenders)),
        preamble_publication_ids=tuple(preamble_publication_ids),
        excluded_source_provisions=excluded,
        source_span=(start, len(normalized)),
        rule_id="POLAND.CHECKPOINT.PREAMBLE_INCLUSION_EXCLUSION",
    )


@dataclass(frozen=True, slots=True)
class PLCheckpointResidual:
    locator: str
    rule_id: str
    reason: str
    snippet: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        if not self.locator or not self.rule_id or not self.reason:
            raise ValueError("PLCheckpointResidual identity fields are required")
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_residual.v1",
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "blocking": self.blocking,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLConsolidatedCheckpointCandidate:
    notice_publication_id: str
    target_publication_id: str
    notice_publication_date: str
    legal_as_of: str
    notice_metadata_locator: str
    notice_html_locator: str
    notice_pdf_locator: str
    target_present: bool
    disposition: PLCheckpointDisposition
    rule_id: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.consolidated_checkpoint_candidate.v1",
            "notice_publication_id": self.notice_publication_id,
            "target_publication_id": self.target_publication_id,
            "notice_publication_date": self.notice_publication_date,
            "legal_as_of": self.legal_as_of,
            "notice_metadata_locator": self.notice_metadata_locator,
            "notice_html_locator": self.notice_html_locator,
            "notice_pdf_locator": self.notice_pdf_locator,
            "target_present": self.target_present,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "preamble_status": "not_parsed",
            "incorporated_amenders": [],
            "excluded_source_provisions": [],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLConsolidatedCheckpoint:
    """Parsed notice preamble for one official consolidated checkpoint.

    This is a comparison-planning carrier.  It cannot mint an operation and
    therefore remains outside replay authority.
    """

    candidate: PLConsolidatedCheckpointCandidate
    preamble_text: str
    preamble_status: PLCheckpointPreambleStatus
    incorporated_amenders: tuple[str, ...]
    excluded_source_provisions: tuple[str, ...]
    source_span: tuple[int, int] | None
    rule_id: str
    preamble_publication_ids: tuple[str, ...] = ()
    residual_reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "incorporated_amenders", tuple(self.incorporated_amenders))
        object.__setattr__(self, "preamble_publication_ids", tuple(self.preamble_publication_ids))
        object.__setattr__(self, "excluded_source_provisions", tuple(self.excluded_source_provisions))
        if self.preamble_status is PLCheckpointPreambleStatus.PARSED and not self.preamble_text:
            raise ValueError("parsed checkpoint preamble must carry source text")
        if self.preamble_status is PLCheckpointPreambleStatus.RESIDUAL and not self.residual_reason:
            raise ValueError("checkpoint preamble residual requires a reason")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.consolidated_checkpoint.v1",
            "notice_publication_id": self.candidate.notice_publication_id,
            "target_publication_id": self.candidate.target_publication_id,
            "legal_as_of": self.candidate.legal_as_of,
            "preamble_text": self.preamble_text,
            "preamble_status": self.preamble_status.value,
            "incorporated_amenders": list(self.incorporated_amenders),
            "preamble_publication_ids": list(self.preamble_publication_ids),
            "excluded_source_provisions": list(self.excluded_source_provisions),
            "source_span": list(self.source_span) if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "residual_reason": self.residual_reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointAttachmentCandidate:
    """One explicitly identified T/U attachment manifestation."""

    text_type_code: str
    file_name: str
    locator: str
    present: bool
    payload_sha256: str = ""
    byte_count: int = 0

    def __post_init__(self) -> None:
        if not self.text_type_code or not self.file_name or not self.locator:
            raise ValueError("checkpoint attachment identity is required")
        if self.byte_count < 0:
            raise ValueError("checkpoint attachment byte_count must be non-negative")
        if self.present and not self.payload_sha256:
            raise ValueError("present checkpoint attachment requires a digest")
        if not self.present and self.payload_sha256:
            raise ValueError("missing checkpoint attachment cannot carry a digest")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_attachment_candidate.v1",
            "text_type_code": self.text_type_code,
            "file_name": self.file_name,
            "locator": self.locator,
            "present": self.present,
            "payload_sha256": self.payload_sha256,
            "byte_count": self.byte_count,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointAttachmentReport:
    """Archive-backed checkpoint evidence and attachment admission account."""

    candidate: PLConsolidatedCheckpointCandidate
    disposition: PLCheckpointAttachmentDisposition
    checkpoint: PLConsolidatedCheckpoint | None
    target_metadata_locator: str
    target_metadata_present: bool
    relation_confirmed: bool
    notice_html_locator: str
    notice_html_lane: PLCheckpointNoticeHtmlLane | None
    notice_html_sha256: str
    notice_pdf_locator: str
    notice_pdf_sha256: str
    attachment_candidates: tuple[PLCheckpointAttachmentCandidate, ...]
    selected_attachment: PLCheckpointAttachmentCandidate | None
    residuals: tuple[PLCheckpointResidual, ...]
    archive_path: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "attachment_candidates", tuple(self.attachment_candidates))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if self.notice_html_locator and self.notice_html_lane is None:
            raise ValueError("notice HTML lane is required when a locator is selected")
        if not self.notice_html_locator and self.notice_html_sha256:
            raise ValueError("notice HTML digest requires a selected locator")
        if self.notice_pdf_locator and not self.notice_pdf_sha256:
            raise ValueError("notice PDF locator requires a digest")
        if self.selected_attachment is not None and not self.selected_attachment.present:
            raise ValueError("selected checkpoint attachment must be present")

    @property
    def legal_as_of(self) -> str:
        return self.candidate.legal_as_of

    @property
    def attachment_sha256(self) -> str:
        return "" if self.selected_attachment is None else self.selected_attachment.payload_sha256

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_attachment_report.v1",
            "archive_path": self.archive_path,
            "candidate": self.candidate.to_jsonable(),
            "disposition": self.disposition.value,
            "checkpoint": self.checkpoint.to_jsonable() if self.checkpoint is not None else None,
            "legal_as_of": self.legal_as_of,
            "target_metadata_locator": self.target_metadata_locator,
            "target_metadata_present": self.target_metadata_present,
            "relation_confirmed": self.relation_confirmed,
            "notice_html_locator": self.notice_html_locator,
            "notice_html_lane": self.notice_html_lane.value if self.notice_html_lane is not None else None,
            "notice_html_sha256": self.notice_html_sha256,
            "notice_pdf_locator": self.notice_pdf_locator,
            "notice_pdf_sha256": self.notice_pdf_sha256,
            "attachment_candidates": [row.to_jsonable() for row in self.attachment_candidates],
            "selected_attachment": self.selected_attachment.to_jsonable()
            if self.selected_attachment is not None
            else None,
            "attachment_sha256": self.attachment_sha256,
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointIndexReport:
    archive_path: str
    total_detail_locators: int
    parsed_detail_locators: int
    candidates: tuple[PLConsolidatedCheckpointCandidate, ...]
    disposition_counts: tuple[tuple[str, int], ...]
    residuals: tuple[PLCheckpointResidual, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_CHECKPOINT_SCHEMA,
            "archive_path": self.archive_path,
            "total_detail_locators": self.total_detail_locators,
            "parsed_detail_locators": self.parsed_detail_locators,
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "disposition_counts": [{"disposition": key, "count": count} for key, count in self.disposition_counts],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


_API_ACT_PREFIX = "https://api.sejm.gov.pl/eli/acts/"
_CHECKPOINT_ATTACHMENT_CODES = frozenset({"T", "U"})


def _api_text_locator(metadata_locator: str, suffix: str) -> str:
    if not metadata_locator.startswith(_API_ACT_PREFIX):
        return ""
    return f"{metadata_locator}/{suffix}"


def _api_text_file_locator(metadata_locator: str, text_type_code: str, file_name: str) -> str:
    return f"{metadata_locator}/text/{quote(text_type_code, safe='')}/{quote(file_name, safe='')}"


def _checkpoint_html_text(payload: bytes) -> str:
    """Convert a selected official HTML manifestation to bounded source text."""

    try:
        decoded = payload.decode("utf-8")
        root = lxml_html.fromstring(decoded)
    except (etree.ParserError, TypeError, ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"POLAND.CHECKPOINT.HTML_PARSE: {exc}") from exc
    text_parts = cast(tuple[str, ...], tuple(root.itertext()))
    return " ".join(" ".join(text_parts).split())


def _checkpoint_known_amenders(metadata: PolandActMetadata) -> tuple[str, ...]:
    """Keep only typed ELI relation categories that explicitly name amenders."""

    return tuple(
        sorted(
            {
                reference.target_id
                for reference in metadata.references
                if reference.category == "Akty zmieniające"
            }
        )
    )


def _checkpoint_residual(
    locator: str,
    rule_id: str,
    reason: str,
    *,
    snippet: str = "",
    blocking: bool = True,
) -> PLCheckpointResidual:
    return PLCheckpointResidual(
        locator=locator,
        rule_id=rule_id,
        reason=reason,
        snippet=snippet,
        blocking=blocking,
    )


def load_poland_checkpoint_attachment(
    archive: PLCheckpointArchive,
    candidate: PLConsolidatedCheckpointCandidate,
    *,
    attachment_text_type_code: str | None = None,
    archive_path: str = "",
) -> PLCheckpointAttachmentReport:
    """Attach one archived official checkpoint without repairing replay.

    The loader has no implicit text-code preference.  If both the official
    ``T`` and ``U`` manifestations exist, callers must name the intended lane;
    otherwise both remain evidence and the report is partial with an explicit
    ambiguity residual.  The notice HTML lane is similarly recorded: the ELI
    web locator is preferred when archived, then API ``text.html`` and its
    typed ``H`` file.
    """

    residuals: list[PLCheckpointResidual] = []
    metadata_payload = archive.get(candidate.notice_metadata_locator)
    notice_metadata: PolandActMetadata | None = None
    if metadata_payload is None:
        residuals.append(
            _checkpoint_residual(
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.NOTICE_DETAIL_MISSING",
                "notice metadata detail is absent from the archive",
            )
        )
    else:
        try:
            notice_metadata = parse_poland_act_metadata_bytes(metadata_payload)
        except PolandMetadataParseError as exc:
            residuals.append(
                _checkpoint_residual(
                    candidate.notice_metadata_locator,
                    exc.rule_id,
                    exc.reason,
                    snippet=exc.snippet,
                )
            )

    target_metadata_locator = f"{_API_ACT_PREFIX}{candidate.target_publication_id}"
    target_payload = archive.get(target_metadata_locator)
    target_metadata_present = target_payload is not None
    if not target_metadata_present:
        residuals.append(
            _checkpoint_residual(
                target_metadata_locator,
                "POLAND.CHECKPOINT.TARGET_DETAIL_MISSING",
                "target normative work metadata is absent from the archive",
            )
        )
    elif target_payload is not None:
        try:
            parse_poland_act_metadata_bytes(target_payload)
        except PolandMetadataParseError as exc:
            residuals.append(
                _checkpoint_residual(target_metadata_locator, exc.rule_id, exc.reason, snippet=exc.snippet)
            )

    relation_confirmed = False
    if notice_metadata is not None:
        relation_confirmed = any(
            reference.category == _CHECKPOINT_CATEGORY
            and reference.target_id == candidate.target_publication_id
            for reference in notice_metadata.references
        )
        if not relation_confirmed:
            residuals.append(
                _checkpoint_residual(
                    candidate.notice_metadata_locator,
                    "POLAND.CHECKPOINT.TARGET_RELATION_MISSING",
                    "notice metadata does not confirm the indexed consolidated-text target",
                    blocking=True,
                )
            )

    if not candidate.legal_as_of:
        residuals.append(
            _checkpoint_residual(
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.LEGAL_STATUS_DATE_REQUIRED",
                "checkpoint comparison requires legalStatusDate; publication date is not a substitute",
            )
        )

    html_attempts: tuple[tuple[PLCheckpointNoticeHtmlLane, str], ...] = tuple(
        pair
        for pair in (
            (PLCheckpointNoticeHtmlLane.ELI_WEB, candidate.notice_html_locator),
            (PLCheckpointNoticeHtmlLane.API_TEXT, _api_text_locator(candidate.notice_metadata_locator, "text.html")),
            (PLCheckpointNoticeHtmlLane.API_TEXT_H, _api_text_locator(candidate.notice_metadata_locator, "text/H/text.html")),
        )
        if pair[1]
    )
    notice_html_locator = ""
    notice_html_lane: PLCheckpointNoticeHtmlLane | None = None
    notice_html_sha256 = ""
    notice_html_payload: bytes | None = None
    for lane, locator in html_attempts:
        payload = archive.get(locator)
        if payload is not None:
            notice_html_locator = locator
            notice_html_lane = lane
            notice_html_payload = payload
            notice_html_sha256 = sha256(payload).hexdigest()
            break
    if notice_html_payload is None:
        residuals.append(
            _checkpoint_residual(
                candidate.notice_html_locator,
                "POLAND.CHECKPOINT.NOTICE_HTML_MISSING",
                "no explicit notice HTML lane is present in the archive",
                snippet="; ".join(locator for _, locator in html_attempts),
            )
        )

    checkpoint: PLConsolidatedCheckpoint | None = None
    if notice_html_payload is not None:
        try:
            preamble_text = _checkpoint_html_text(notice_html_payload)
        except ValueError as exc:
            residuals.append(
                _checkpoint_residual(
                    notice_html_locator,
                    "POLAND.CHECKPOINT.NOTICE_HTML_PARSE",
                    str(exc),
                    snippet=notice_html_payload[:400].decode("utf-8", errors="replace"),
                )
            )
        else:
            known_amenders = _checkpoint_known_amenders(notice_metadata) if notice_metadata is not None else ()
            checkpoint = parse_poland_checkpoint_preamble(
                preamble_text,
                candidate,
                known_amenders=known_amenders,
            )
            if checkpoint.preamble_status is PLCheckpointPreambleStatus.RESIDUAL:
                residuals.append(
                    _checkpoint_residual(
                        notice_html_locator,
                        checkpoint.rule_id,
                        checkpoint.residual_reason,
                        snippet=checkpoint.preamble_text,
                    )
                )
            elif not known_amenders:
                residuals.append(
                    _checkpoint_residual(
                        notice_html_locator,
                        "POLAND.CHECKPOINT.PREAMBLE_AMENDER_LIST_UNRESOLVED",
                        "preamble was parsed, but no typed ELI relation category explicitly lists amenders",
                        snippet=checkpoint.preamble_text,
                        blocking=False,
                    )
                )

    notice_pdf_locator = ""
    notice_pdf_sha256 = ""
    pdf_attempts = tuple(
        locator
        for locator in (
            candidate.notice_pdf_locator,
            _api_text_locator(candidate.notice_metadata_locator, "text.pdf"),
        )
        if locator
    )
    for locator in pdf_attempts:
        payload = archive.get(locator)
        if payload is not None:
            notice_pdf_locator = locator
            notice_pdf_sha256 = sha256(payload).hexdigest()
            break
    if not notice_pdf_locator:
        residuals.append(
            _checkpoint_residual(
                candidate.notice_pdf_locator,
                "POLAND.CHECKPOINT.NOTICE_PDF_MISSING",
                "official notice PDF is not archived; HTML remains a separate source lane",
                snippet="; ".join(pdf_attempts),
                blocking=False,
            )
        )

    attachment_candidates: list[PLCheckpointAttachmentCandidate] = []
    if notice_metadata is not None:
        text_rows = tuple(
            row
            for row in notice_metadata.texts
            if row.kind.upper() in _CHECKPOINT_ATTACHMENT_CODES
        )
        if not text_rows:
            residuals.append(
                _checkpoint_residual(
                    candidate.notice_metadata_locator,
                    "POLAND.CHECKPOINT.ATTACHMENT_TEXT_CODE_MISSING",
                    "notice metadata exposes no T/U attachment manifestation",
                )
            )
        for row in text_rows:
            locator = _api_text_file_locator(candidate.notice_metadata_locator, row.kind, row.file_name)
            payload = archive.get(locator)
            if payload is None:
                attachment_candidates.append(
                    PLCheckpointAttachmentCandidate(
                        text_type_code=row.kind,
                        file_name=row.file_name,
                        locator=locator,
                        present=False,
                    )
                )
                residuals.append(
                    _checkpoint_residual(
                        locator,
                        "POLAND.CHECKPOINT.ATTACHMENT_MISSING",
                        "metadata-listed consolidated attachment is absent from the archive",
                    )
                )
            else:
                attachment_candidates.append(
                    PLCheckpointAttachmentCandidate(
                        text_type_code=row.kind,
                        file_name=row.file_name,
                        locator=locator,
                        present=True,
                        payload_sha256=sha256(payload).hexdigest(),
                        byte_count=len(payload),
                    )
                )

    available = tuple(row for row in attachment_candidates if row.present)
    selected_attachment: PLCheckpointAttachmentCandidate | None = None
    if attachment_text_type_code is not None:
        if not attachment_text_type_code:
            raise ValueError("attachment_text_type_code cannot be empty")
        matching = tuple(
            row for row in available if row.text_type_code.casefold() == attachment_text_type_code.casefold()
        )
        if len(matching) == 1:
            selected_attachment = matching[0]
        elif not matching:
            residuals.append(
                _checkpoint_residual(
                    candidate.notice_metadata_locator,
                    "POLAND.CHECKPOINT.ATTACHMENT_CODE_NOT_FOUND",
                    f"explicit attachment code {attachment_text_type_code!r} has no archived manifestation",
                )
            )
        else:
            residuals.append(
                _checkpoint_residual(
                    candidate.notice_metadata_locator,
                    "POLAND.CHECKPOINT.ATTACHMENT_CODE_AMBIGUOUS",
                    f"explicit attachment code {attachment_text_type_code!r} names multiple files",
                )
            )
    elif len(available) == 1:
        selected_attachment = available[0]
    elif len(available) > 1:
        residuals.append(
            _checkpoint_residual(
                candidate.notice_metadata_locator,
                "POLAND.CHECKPOINT.ATTACHMENT_TEXT_CODE_AMBIGUOUS",
                "both T/U attachment manifestations are present; choose a code explicitly",
                snippet=", ".join(row.locator for row in available),
            )
        )

    blocking = any(residual.blocking for residual in residuals)
    if selected_attachment is not None and not blocking:
        disposition = PLCheckpointAttachmentDisposition.ATTACHED
    elif selected_attachment is not None or checkpoint is not None or notice_html_locator:
        disposition = PLCheckpointAttachmentDisposition.PARTIAL
    else:
        disposition = PLCheckpointAttachmentDisposition.BLOCKED
    return PLCheckpointAttachmentReport(
        candidate=candidate,
        disposition=disposition,
        checkpoint=checkpoint,
        target_metadata_locator=target_metadata_locator,
        target_metadata_present=target_metadata_present,
        relation_confirmed=relation_confirmed,
        notice_html_locator=notice_html_locator,
        notice_html_lane=notice_html_lane,
        notice_html_sha256=notice_html_sha256,
        notice_pdf_locator=notice_pdf_locator,
        notice_pdf_sha256=notice_pdf_sha256,
        attachment_candidates=tuple(attachment_candidates),
        selected_attachment=selected_attachment,
        residuals=tuple(residuals),
        archive_path=archive_path,
    )


def load_poland_checkpoint_attachment_farchive(
    path: Path,
    candidate: PLConsolidatedCheckpointCandidate,
    *,
    attachment_text_type_code: str | None = None,
) -> PLCheckpointAttachmentReport:
    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        return load_poland_checkpoint_attachment(
            archive,
            candidate,
            attachment_text_type_code=attachment_text_type_code,
            archive_path=str(path),
        )


def _detail_locators(archive: PLCheckpointArchive) -> tuple[str, ...]:
    return tuple(sorted(locator for locator in archive.locators("https://api.sejm.gov.pl/eli/acts/%/%") if _DETAIL_RE.fullmatch(locator)))


def index_poland_checkpoints(
    archive: PLCheckpointArchive,
    *,
    archive_path: str = "",
) -> PLCheckpointIndexReport:
    locators = _detail_locators(archive)
    metadata_by_id: dict[str, PolandActMetadata] = {}
    residuals: list[PLCheckpointResidual] = []
    for locator in locators:
        payload = archive.get(locator)
        if payload is None:
            residuals.append(PLCheckpointResidual(locator, "POLAND.CHECKPOINT_DETAIL_MISSING", "detail response is absent from the archive"))
            continue
        try:
            metadata = parse_poland_act_metadata_bytes(payload)
        except PolandMetadataParseError as exc:
            residuals.append(PLCheckpointResidual(locator, exc.rule_id, exc.reason, exc.snippet))
            continue
        metadata_by_id[metadata.act_id.canonical] = metadata

    candidates: list[PLConsolidatedCheckpointCandidate] = []
    disposition_counts: Counter[str] = Counter()
    for notice_id in sorted(metadata_by_id):
        notice = metadata_by_id[notice_id]
        for reference in notice.references:
            if reference.category != _CHECKPOINT_CATEGORY:
                continue
            target_id = reference.target_id
            target_present = target_id in metadata_by_id
            if not notice.legal_status_date:
                disposition = PLCheckpointDisposition.MISSING_LEGAL_STATUS_DATE
                rule_id = "POLAND.CHECKPOINT.LEGAL_STATUS_DATE_MISSING"
            elif not target_present:
                disposition = PLCheckpointDisposition.TARGET_ABSENT
                rule_id = "POLAND.CHECKPOINT.TARGET_ABSENT"
            else:
                disposition = PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE
                rule_id = "POLAND.CHECKPOINT.PREAMBLE_PENDING"
            disposition_counts[disposition.value] += 1
            notice_locator = f"https://api.sejm.gov.pl/eli/acts/{notice_id}"
            candidates.append(
                PLConsolidatedCheckpointCandidate(
                    notice_publication_id=notice_id,
                    target_publication_id=target_id,
                    notice_publication_date=notice.publication_date,
                    legal_as_of=notice.legal_status_date,
                    notice_metadata_locator=notice_locator,
                    notice_html_locator=f"https://eli.gov.pl/eli/{notice_id}/tj/pol/html",
                    notice_pdf_locator=f"https://eli.gov.pl/eli/{notice_id}/tj/pol/pdf",
                    target_present=target_present,
                    disposition=disposition,
                    rule_id=rule_id,
                )
            )
    return PLCheckpointIndexReport(
        archive_path=archive_path,
        total_detail_locators=len(locators),
        parsed_detail_locators=len(metadata_by_id),
        candidates=tuple(candidates),
        disposition_counts=tuple(sorted(disposition_counts.items())),
        residuals=tuple(residuals),
    )


def index_poland_checkpoints_farchive(path: Path) -> PLCheckpointIndexReport:
    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        return index_poland_checkpoints(archive, archive_path=str(path))


__all__ = [
    "PLCheckpointPreambleStatus",
    "PLCheckpointDisposition",
    "PLCheckpointAttachmentDisposition",
    "PLCheckpointNoticeHtmlLane",
    "PLCheckpointIndexReport",
    "PLCheckpointResidual",
    "PLCheckpointAttachmentCandidate",
    "PLCheckpointAttachmentReport",
    "PLConsolidatedCheckpoint",
    "PLConsolidatedCheckpointCandidate",
    "POLAND_CHECKPOINT_SCHEMA",
    "index_poland_checkpoints",
    "index_poland_checkpoints_farchive",
    "load_poland_checkpoint_attachment",
    "load_poland_checkpoint_attachment_farchive",
    "parse_poland_checkpoint_preamble",
]
