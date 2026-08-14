"""Read-only source census for the Polish ELI archive.

The census is deliberately an evidence/projection surface.  It describes what
the keeper exposed and which bytes are present; it does not decide that a text
code is authoritative, that a reference has legal effect, or that a source is
safe to replay.  Unknown ``texts[].type`` values therefore remain opaque
observations instead of being coerced into a guessed role.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.poland.eli_api import (
    PLApiParseError,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
    official_journal_landing_locator,
)
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.substrate.canonical_json import JsonValue


POLAND_CENSUS_SCHEMA = "lawvm.poland.source_census.v1"
_DETAIL_RE = re.compile(r"^https://api\.sejm\.gov\.pl/eli/acts/(?P<publisher>[A-Z][A-Z0-9_-]*)/(?P<year>[0-9]{4})/(?P<position>[0-9]+)$")
_AMENDER_CATEGORY = "Akty zmienione"


class PLCensusDisposition(StrEnum):
    CLASSIFIED = "classified"
    MISSING_ARTIFACT = "missing_artifact"
    PARSE_RESIDUAL = "parse_residual"


class PLCorrespondenceStatus(StrEnum):
    BOTH_PRESENT_UNCOMPARED = "both_present_uncompared"
    BOTH_PRESENT_BYTE_IDENTICAL = "both_present_byte_identical"
    BOTH_PRESENT_BYTE_DIFFERENT = "both_present_byte_different"
    HTML_ONLY = "html_only"
    PDF_ONLY = "pdf_only"
    NEITHER_PRESENT = "neither_present"


class PLReadOnlyArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...

    def has(self, locator: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class PLCensusResidual:
    """A source unit that could not be classified without guessing."""

    locator: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.locator or not self.rule_id or not self.reason:
            raise ValueError("PLCensusResidual requires locator, rule_id, and reason")
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.census_residual.v1",
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTextCodeObservation:
    """One opaque ``texts[]`` entry and its archived response presence."""

    publication_id: str
    raw_type_code: str
    file_name: str
    locator: str
    payload_present: bool
    payload_bytes: int
    payload_sha256: str

    def __post_init__(self) -> None:
        if not self.publication_id or not self.raw_type_code or not self.file_name or not self.locator:
            raise ValueError("PLTextCodeObservation identity fields are required")
        if self.payload_bytes < 0:
            raise ValueError("PLTextCodeObservation.payload_bytes must be non-negative")
        if self.payload_present and not self.payload_sha256:
            raise ValueError("present text observations require a digest")
        if not self.payload_present and (self.payload_bytes or self.payload_sha256):
            raise ValueError("missing text observations cannot carry payload data")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.text_code_observation.v1",
            "publication_id": self.publication_id,
            "raw_type_code": self.raw_type_code,
            "file_name": self.file_name,
            "locator": self.locator,
            "payload_present": self.payload_present,
            "payload_bytes": self.payload_bytes,
            "payload_sha256": self.payload_sha256,
            "role_status": "opaque_until_census_adjudication",
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLHtmlPdfCorrespondence:
    """Presence/digest account; semantic text comparison is a later phase."""

    publication_id: str
    html_locator: str
    pdf_locator: str
    status: PLCorrespondenceStatus
    html_bytes: int
    pdf_bytes: int
    html_sha256: str
    pdf_sha256: str
    official_pdf_locators: tuple[str, ...] = ()
    official_pdf_sha256: tuple[str, ...] = ()
    official_pdf_bytes: tuple[int, ...] = ()
    comparison_status: str = "byte_formats_not_semantically_compared"

    def __post_init__(self) -> None:
        object.__setattr__(self, "official_pdf_locators", tuple(self.official_pdf_locators))
        object.__setattr__(self, "official_pdf_sha256", tuple(self.official_pdf_sha256))
        object.__setattr__(self, "official_pdf_bytes", tuple(self.official_pdf_bytes))
        if len(self.official_pdf_locators) != len(self.official_pdf_sha256):
            raise ValueError("official PDF locator/digest rows must have equal length")
        if len(self.official_pdf_locators) != len(self.official_pdf_bytes):
            raise ValueError("official PDF locator/size rows must have equal length")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.html_pdf_correspondence.v1",
            "publication_id": self.publication_id,
            "html_locator": self.html_locator,
            "pdf_locator": self.pdf_locator,
            "status": self.status.value,
            "html_bytes": self.html_bytes,
            "pdf_bytes": self.pdf_bytes,
            "html_sha256": self.html_sha256,
            "pdf_sha256": self.pdf_sha256,
            "official_pdf_locators": list(self.official_pdf_locators),
            "official_pdf_sha256": list(self.official_pdf_sha256),
            "official_pdf_bytes": list(self.official_pdf_bytes),
            "comparison_status": self.comparison_status,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSourceCensusRow:
    """One selected publication row from the source census."""

    publication_id: str
    year: int
    act_type: str
    title: str
    publication_date: str
    legal_status_date: str
    has_html_metadata: bool | None
    has_pdf_metadata: bool | None
    has_html_artifact: bool
    has_pdf_artifact: bool
    has_structure_artifact: bool
    raw_text_codes: tuple[str, ...]
    reference_categories: tuple[str, ...]
    amendment_candidate: bool
    amendment_candidate_reason: str
    disposition: PLCensusDisposition = PLCensusDisposition.CLASSIFIED

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.source_census_row.v1",
            "publication_id": self.publication_id,
            "year": self.year,
            "act_type": self.act_type,
            "title": self.title,
            "publication_date": self.publication_date,
            "legal_status_date": self.legal_status_date,
            "has_html_metadata": self.has_html_metadata,
            "has_pdf_metadata": self.has_pdf_metadata,
            "has_html_artifact": self.has_html_artifact,
            "has_pdf_artifact": self.has_pdf_artifact,
            "has_structure_artifact": self.has_structure_artifact,
            "raw_text_codes": list(self.raw_text_codes),
            "reference_categories": list(self.reference_categories),
            "amendment_candidate": self.amendment_candidate,
            "amendment_candidate_reason": self.amendment_candidate_reason,
            "disposition": self.disposition.value,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSourceCensusReport:
    """Deterministic account of the selected census and all parse residuals."""

    archive_path: str
    total_detail_locators: int
    parsed_detail_locators: int
    selected_publications: tuple[str, ...]
    rows: tuple[PLSourceCensusRow, ...]
    text_code_counts: tuple[tuple[str, int], ...]
    act_type_counts: tuple[tuple[str, int], ...]
    year_counts: tuple[tuple[int, int], ...]
    residuals: tuple[PLCensusResidual, ...]
    correspondence: tuple[PLHtmlPdfCorrespondence, ...]
    text_observations: tuple[PLTextCodeObservation, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_CENSUS_SCHEMA,
            "archive_path": self.archive_path,
            "total_detail_locators": self.total_detail_locators,
            "parsed_detail_locators": self.parsed_detail_locators,
            "selected_publications": list(self.selected_publications),
            "rows": [row.to_jsonable() for row in self.rows],
            "text_code_counts": [{"code": code, "count": count} for code, count in self.text_code_counts],
            "act_type_counts": [{"act_type": kind, "count": count} for kind, count in self.act_type_counts],
            "year_counts": [{"year": year, "count": count} for year, count in self.year_counts],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "correspondence": [row.to_jsonable() for row in self.correspondence],
            "text_observations": [row.to_jsonable() for row in self.text_observations],
            "replay_authorized": False,
        }


def _detail_locators(archive: PLReadOnlyArchive) -> tuple[str, ...]:
    values = [locator for locator in archive.locators("https://api.sejm.gov.pl/eli/acts/%/%") if _DETAIL_RE.fullmatch(locator)]
    return tuple(sorted(values))


def _text_file_locator(detail_locator: str, raw_type_code: str, file_name: str) -> str:
    return f"{detail_locator}/text/{raw_type_code}/{file_name}"


def _digest(payload: bytes | None) -> tuple[int, str]:
    if payload is None:
        return 0, ""
    return len(payload), hashlib.sha256(payload).hexdigest()


def _correspondence(
    archive: PLReadOnlyArchive,
    publication: PLPublicationRef,
    detail_locator: str,
) -> tuple[PLHtmlPdfCorrespondence, tuple[PLCensusResidual, ...]]:
    publication_id = publication.identity_key
    html_locator = f"{detail_locator}/text.html"
    pdf_locator = f"{detail_locator}/text.pdf"
    html = archive.get(html_locator)
    pdf = archive.get(pdf_locator)
    html_present = html is not None
    pdf_present = pdf is not None
    if html_present and pdf_present:
        status = PLCorrespondenceStatus.BOTH_PRESENT_UNCOMPARED
    elif html_present:
        status = PLCorrespondenceStatus.HTML_ONLY
    elif pdf_present:
        status = PLCorrespondenceStatus.PDF_ONLY
    else:
        status = PLCorrespondenceStatus.NEITHER_PRESENT
    html_bytes, html_sha256 = _digest(html)
    pdf_bytes, pdf_sha256 = _digest(pdf)
    residuals: list[PLCensusResidual] = []
    try:
        official_landing = official_journal_landing_locator(publication)
    except ValueError as exc:
        residuals.append(
            PLCensusResidual(
                detail_locator,
                "POLAND.CENSUS.OFFICIAL_LANDING_UNSUPPORTED",
                str(exc),
            )
        )
        official_landing = ""
    landing_payload = archive.get(official_landing) if official_landing else None
    official_locators: list[str] = []
    official_digests: list[str] = []
    official_sizes: list[int] = []
    if landing_payload is None:
        if official_landing:
            residuals.append(
                PLCensusResidual(
                    official_landing,
                    "POLAND.CENSUS.OFFICIAL_LANDING_MISSING",
                    "official journal landing page is absent from the archive",
                )
            )
    else:
        try:
            discovered = discover_official_pdf_links(landing_payload, page_locator=official_landing)
        except PLApiParseError as exc:
            residuals.append(
                PLCensusResidual(
                    official_landing,
                    exc.rule_id,
                    exc.reason,
                    exc.snippet,
                )
            )
        else:
            for locator in discovered:
                if not is_official_publication_pdf_link(publication, locator):
                    continue
                official_payload = archive.get(locator)
                if official_payload is None:
                    residuals.append(
                        PLCensusResidual(
                            locator,
                            "POLAND.CENSUS.OFFICIAL_PDF_MISSING",
                            "official journal landing lists a PDF absent from the archive",
                        )
                    )
                    continue
                size, digest = _digest(official_payload)
                official_locators.append(locator)
                official_digests.append(digest)
                official_sizes.append(size)
    if pdf is not None and official_digests:
        if pdf_sha256 in official_digests:
            status = PLCorrespondenceStatus.BOTH_PRESENT_BYTE_IDENTICAL
            comparison_status = "api_pdf_matches_official_pdf_bytes"
        else:
            status = PLCorrespondenceStatus.BOTH_PRESENT_BYTE_DIFFERENT
            comparison_status = "api_pdf_differs_from_official_pdf_bytes"
    elif pdf is not None and official_locators:
        comparison_status = "api_pdf_present_official_pdf_unreadable"
    elif pdf is not None:
        comparison_status = "official_pdf_not_archived"
    elif official_locators:
        comparison_status = "api_pdf_missing_official_pdf_present"
    else:
        comparison_status = "no_official_pdf_pair"
    return PLHtmlPdfCorrespondence(
        publication_id=publication_id,
        html_locator=html_locator,
        pdf_locator=pdf_locator,
        status=status,
        html_bytes=html_bytes,
        pdf_bytes=pdf_bytes,
        html_sha256=html_sha256,
        pdf_sha256=pdf_sha256,
        official_pdf_locators=tuple(official_locators),
        official_pdf_sha256=tuple(official_digests),
        official_pdf_bytes=tuple(official_sizes),
        comparison_status=comparison_status,
    ), tuple(residuals)


def _select_publications(metadata: tuple[tuple[str, PolandActMetadata], ...], sample_size: int | None) -> tuple[str, ...]:
    if sample_size is None:
        return tuple(locator for locator, _ in metadata)
    if sample_size < 1:
        raise ValueError("sample_size must be positive or None")
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for locator, row in metadata:
        era = "2012-2015" if row.act_id.year <= 2015 else "2016-2025" if row.act_id.year <= 2025 else "2026+"
        amendment_lane = "amender_candidate" if any(ref.category == _AMENDER_CATEGORY for ref in row.references) else "other"
        groups[(era, amendment_lane)].append(locator)
    ordered_groups = sorted(groups)
    selected: list[str] = []
    cursors = {key: 0 for key in ordered_groups}
    while len(selected) < min(sample_size, len(metadata)):
        progressed = False
        for key in ordered_groups:
            values = groups[key]
            cursor = cursors[key]
            if cursor < len(values):
                selected.append(values[cursor])
                cursors[key] = cursor + 1
                progressed = True
                if len(selected) >= sample_size:
                    break
        if not progressed:
            break
    return tuple(selected)


def census_poland_archive(
    archive: PLReadOnlyArchive,
    *,
    archive_path: str = "",
    sample_size: int | None = 1000,
) -> PLSourceCensusReport:
    """Build a deterministic source census from a read-only archive.

    ``sample_size`` limits detailed manifestation reads, but every exact act
    detail locator is parsed/accounted so missing or malformed metadata cannot
    disappear behind the sample boundary.
    """

    locators = _detail_locators(archive)
    parsed: list[tuple[str, PolandActMetadata]] = []
    residuals: list[PLCensusResidual] = []
    for locator in locators:
        payload = archive.get(locator)
        if payload is None:
            residuals.append(PLCensusResidual(locator, "POLAND.CENSUS_DETAIL_MISSING", "detail response is absent from the archive"))
            continue
        try:
            parsed.append((locator, parse_poland_act_metadata_bytes(payload)))
        except PolandMetadataParseError as exc:
            residuals.append(PLCensusResidual(locator, exc.rule_id, exc.reason, exc.snippet))

    selected = _select_publications(tuple(parsed), sample_size)
    by_locator = {locator: row for locator, row in parsed}
    rows: list[PLSourceCensusRow] = []
    correspondence: list[PLHtmlPdfCorrespondence] = []
    text_observations: list[PLTextCodeObservation] = []
    for locator in selected:
        metadata = by_locator[locator]
        text_codes = tuple(text.kind for text in metadata.texts)
        html_locator = f"{locator}/text.html"
        pdf_locator = f"{locator}/text.pdf"
        struct_locator = f"{locator}/struct"
        has_html = archive.has(html_locator)
        has_pdf = archive.has(pdf_locator)
        row, correspondence_residuals = _correspondence(archive, metadata.publication_ref, locator)
        correspondence.append(row)
        residuals.extend(correspondence_residuals)
        for text in metadata.texts:
            text_locator = _text_file_locator(locator, text.kind, text.file_name)
            payload = archive.get(text_locator)
            payload_bytes, payload_sha256 = _digest(payload)
            text_observations.append(
                PLTextCodeObservation(
                    publication_id=metadata.act_id.canonical,
                    raw_type_code=text.kind,
                    file_name=text.file_name,
                    locator=text_locator,
                    payload_present=payload is not None,
                    payload_bytes=payload_bytes,
                    payload_sha256=payload_sha256,
                )
            )
            if payload is None:
                residuals.append(
                    PLCensusResidual(
                        text_locator,
                        "POLAND.CENSUS_TEXT_MANIFESTATION_MISSING",
                        "metadata-listed text manifestation is absent from the archive",
                        text.file_name,
                    )
                )
            else:
                # Retain the observation even when the code is undocumented.
                pass
        rows.append(
            PLSourceCensusRow(
                publication_id=metadata.act_id.canonical,
                year=metadata.act_id.year,
                act_type=metadata.act_type,
                title=metadata.title,
                publication_date=metadata.publication_date,
                legal_status_date=metadata.legal_status_date,
                has_html_metadata=metadata.text_html,
                has_pdf_metadata=metadata.text_pdf,
                has_html_artifact=has_html,
                has_pdf_artifact=has_pdf,
                has_structure_artifact=archive.has(struct_locator),
                raw_text_codes=text_codes,
                reference_categories=tuple(sorted({ref.category for ref in metadata.references})),
                amendment_candidate=any(ref.category == _AMENDER_CATEGORY for ref in metadata.references),
                amendment_candidate_reason=(
                    "metadata contains 'Akty zmienione' references"
                    if any(ref.category == _AMENDER_CATEGORY for ref in metadata.references)
                    else "no amender-reference category observed"
                ),
            )
        )

    # Counts describe the complete parsed metadata universe, not only selected rows.
    all_text_codes: Counter[str] = Counter()
    all_act_types: Counter[str] = Counter()
    all_years: Counter[int] = Counter()
    for _, metadata in parsed:
        all_text_codes.update(text.kind for text in metadata.texts)
        all_act_types[metadata.act_type] += 1
        all_years[metadata.act_id.year] += 1
    return PLSourceCensusReport(
        archive_path=archive_path,
        total_detail_locators=len(locators),
        parsed_detail_locators=len(parsed),
        selected_publications=selected,
        rows=tuple(rows),
        text_code_counts=tuple(sorted(all_text_codes.items())),
        act_type_counts=tuple(sorted(all_act_types.items())),
        year_counts=tuple(sorted(all_years.items())),
        residuals=tuple(residuals),
        correspondence=tuple(correspondence),
        text_observations=tuple(text_observations),
    )


def census_poland_farchive(path: Path, *, sample_size: int | None = 1000) -> PLSourceCensusReport:
    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        return census_poland_archive(archive, archive_path=str(path), sample_size=sample_size)


__all__ = [
    "PLCensusDisposition",
    "PLCensusResidual",
    "PLCorrespondenceStatus",
    "PLHtmlPdfCorrespondence",
    "PLReadOnlyArchive",
    "PLSourceCensusReport",
    "PLSourceCensusRow",
    "PLTextCodeObservation",
    "POLAND_CENSUS_SCHEMA",
    "census_poland_archive",
    "census_poland_farchive",
]
