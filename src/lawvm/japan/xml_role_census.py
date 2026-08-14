"""Bounded observed-corpus census for the Japanese Law XML role matrix."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from io import BytesIO
import xml.etree.ElementTree as ET

from lawvm.core.stage_result import Residual
from lawvm.japan.law_xml import (
    JP_XML_SCHEMA_TAGS,
    JP_XML_SCHEMA_URL,
    _KNOWN_ROLES,
)
from lawvm.japan.models import JPRevisionId, revision_xml_locator
from lawvm.japan.sources import JapanArchiveReader


@dataclass(frozen=True, slots=True)
class JPXmlRoleCensus:
    """Total-accounting projection over archived revision XML documents."""

    schema_url: str
    schema_tag_count: int
    scanned_document_count: int
    parsed_document_count: int
    missing_document_count: int
    parse_failure_count: int
    identity_mismatch_count: int
    multiple_law_body_count: int
    total_tag_count: int
    tag_counts: tuple[tuple[str, int], ...]
    unknown_tags: tuple[str, ...]
    schema_unmapped_tags: tuple[str, ...]
    residuals: tuple[Residual, ...]
    scope_limit: int | None
    omitted_document_count: int

    @property
    def complete(self) -> bool:
        return (
            self.missing_document_count == 0
            and self.parse_failure_count == 0
            and self.identity_mismatch_count == 0
            and self.multiple_law_body_count == 0
            and not self.unknown_tags
            and not self.schema_unmapped_tags
            # A bounded census owns the selected documents, but cannot claim
            # corpus completeness while stable locators were intentionally
            # omitted by ``max_documents``.
            and self.omitted_document_count == 0
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_url": self.schema_url,
            "schema_tag_count": self.schema_tag_count,
            "scanned_document_count": self.scanned_document_count,
            "parsed_document_count": self.parsed_document_count,
            "missing_document_count": self.missing_document_count,
            "parse_failure_count": self.parse_failure_count,
            "identity_mismatch_count": self.identity_mismatch_count,
            "multiple_law_body_count": self.multiple_law_body_count,
            "total_tag_count": self.total_tag_count,
            "tag_counts": {name: count for name, count in self.tag_counts},
            "unknown_tags": list(self.unknown_tags),
            "schema_unmapped_tags": list(self.schema_unmapped_tags),
            "residuals": [
                {
                    "kind": residual.kind,
                    "scope": residual.scope,
                    "reason": residual.reason,
                    "text": residual.text,
                }
                for residual in self.residuals
            ],
            "scope_limit": self.scope_limit,
            "omitted_document_count": self.omitted_document_count,
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class _JPXmlStreamScan:
    """Bounded-memory vocabulary scan for one immutable XML artifact."""

    tag_counts: tuple[tuple[str, int], ...]
    unknown_tags: tuple[str, ...]
    root_tag: str
    law_body_count: int


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _stream_scan_xml(raw: bytes, *, locator: str) -> _JPXmlStreamScan:
    """Count source tags without retaining an XML tree for the full census."""

    counts: Counter[str] = Counter()
    unknown: set[str] = set()
    root_tag = ""
    law_body_count = 0
    depth = 0
    try:
        events = ET.iterparse(BytesIO(raw), events=("start", "end"))
        for event, element in events:
            tag = _local_name(element.tag)
            if event == "start":
                if depth == 0:
                    root_tag = tag
                counts[tag] += 1
                if tag not in _KNOWN_ROLES:
                    unknown.add(tag)
                if tag == "LawBody" and depth == 1:
                    law_body_count += 1
                depth += 1
                continue
            depth -= 1
            element.clear()
    except ET.ParseError as exc:
        raise ValueError(
            f"JAPAN_XML_STREAM_PARSE_UNRESOLVED: {exc}; "
            f"source={locator}; excerpt={raw[:400].decode('utf-8', errors='replace')!r}"
        ) from exc
    if root_tag != "Law":
        raise ValueError(
            f"JAPAN_XML_STREAM_ROOT_UNRESOLVED: expected Law, got {root_tag!r}; "
            f"source={locator}; excerpt={raw[:400].decode('utf-8', errors='replace')!r}"
        )
    if law_body_count == 0:
        raise ValueError(
            "JAPAN_XML_STREAM_LAW_BODY_MISSING: Law root has no direct LawBody; "
            f"source={locator}"
        )
    return _JPXmlStreamScan(
        tag_counts=tuple(sorted(counts.items())),
        unknown_tags=tuple(sorted(unknown)),
        root_tag=root_tag,
        law_body_count=law_body_count,
    )


def build_japan_xml_role_census(
    archive: JapanArchiveReader,
    *,
    max_documents: int | None = None,
) -> JPXmlRoleCensus:
    """Scan revision XML in stable locator order without mutating the archive."""

    if max_documents is not None and max_documents <= 0:
        raise ValueError("max_documents must be positive when supplied")
    locators = sorted(archive.locators("jp://law/%/revision/%.xml"))
    selected = locators if max_documents is None else locators[:max_documents]
    omitted = len(locators) - len(selected)
    tag_counts: Counter[str] = Counter()
    unknown: set[str] = set()
    residuals: list[Residual] = []
    parsed = 0
    missing = 0
    failures = 0
    identity_mismatches = 0
    multiple_law_bodies = 0
    for locator in selected:
        raw = archive.get(locator)
        if raw is None:
            missing += 1
            residuals.append(
                Residual(
                    kind="japan_xml_census_source_missing",
                    reason="revision XML locator was listed but no bytes were readable",
                    scope=locator,
                    source_unit_id=locator,
                    blocking=True,
                )
            )
            continue
        try:
            revision_raw = locator.rsplit("/", 1)[-1].removesuffix(".xml")
            revision_id = JPRevisionId.parse(revision_raw)
        except (ValueError, TypeError) as exc:
            failures += 1
            residuals.append(
                Residual(
                    kind="japan_xml_census_parse_unresolved",
                    reason=str(exc),
                    scope=locator,
                    source_unit_id=locator,
                    text=raw[:400].decode("utf-8", errors="replace"),
                    blocking=True,
                )
            )
            continue
        expected_locator = revision_xml_locator(revision_id)
        if expected_locator != locator:
            identity_mismatches += 1
            residuals.append(
                Residual(
                    kind="japan_xml_census_locator_identity_mismatch",
                    reason=(
                        "revision XML locator path does not agree with the law_id "
                        "embedded in its typed revision identifier; the document "
                        "is not counted under either identity"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=(
                        f"locator={locator}; expected={expected_locator}; "
                        f"revision_id={revision_id.raw}"
                    )[:400],
                    blocking=True,
                )
            )
            continue
        try:
            scan = _stream_scan_xml(raw, locator=locator)
        except (ValueError, TypeError) as exc:
            failures += 1
            residuals.append(
                Residual(
                    kind="japan_xml_census_parse_unresolved",
                    reason=str(exc),
                    scope=locator,
                    source_unit_id=locator,
                    text=raw[:400].decode("utf-8", errors="replace"),
                    blocking=True,
                )
            )
            continue
        parsed += 1
        tag_counts.update(dict(scan.tag_counts))
        unknown.update(scan.unknown_tags)
        if scan.law_body_count > 1:
            multiple_law_bodies += 1
            residuals.append(
                Residual(
                    kind="japan_xml_census_multiple_law_body",
                    reason=(
                        "the XML root contains multiple direct LawBody containers; "
                        "observed lowering must retain this competing container "
                        "as a residual rather than choose one"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=f"direct_law_body_count={scan.law_body_count}",
                    blocking=True,
                )
            )
        for tag in scan.unknown_tags:
            residuals.append(
                Residual(
                    kind="japan_xml_census_unknown_tag",
                    reason=(
                        "archived revision XML contains a source tag outside the "
                        "frontend role map; retain it until a named projection exists"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=tag,
                    blocking=True,
                )
            )
    mapped = set(_role_names())
    schema_unmapped = tuple(sorted(JP_XML_SCHEMA_TAGS - mapped))
    return JPXmlRoleCensus(
        schema_url=JP_XML_SCHEMA_URL,
        schema_tag_count=len(JP_XML_SCHEMA_TAGS),
        scanned_document_count=len(selected),
        parsed_document_count=parsed,
        missing_document_count=missing,
        parse_failure_count=failures,
        identity_mismatch_count=identity_mismatches,
        multiple_law_body_count=multiple_law_bodies,
        total_tag_count=sum(tag_counts.values()),
        tag_counts=tuple(sorted(tag_counts.items())),
        unknown_tags=tuple(sorted(unknown)),
        schema_unmapped_tags=schema_unmapped,
        residuals=tuple(residuals),
        scope_limit=max_documents,
        omitted_document_count=omitted,
    )


def _role_names() -> tuple[str, ...]:
    # Kept behind a function so this census remains a read-only projection and
    # does not expose the mutable implementation dictionary as its API.
    from lawvm.japan.law_xml import _KNOWN_ROLES

    return tuple(_KNOWN_ROLES)


__all__ = ["JPXmlRoleCensus", "build_japan_xml_role_census"]
