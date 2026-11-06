"""Historical index over archived Korean observed-state source witnesses.

The Legalize cache is a source rail, not a replay rail.  This module gives the
rail a bounded, point-in-time inventory: every archived detail locator and
every historical farchive span is visited oldest-first, parsed by the typed
observed-state parser, and represented by a compact revision row.  No row
becomes an amendment operation or a legal-state mutation.
"""

import json
import sys
from argparse import Namespace
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, cast

from lawvm.korea.archive_protocol import KoreanArchive
from lawvm.korea.observed_state import (
    KoreanObservedSourceIdentity,
    KoreanObservedState,
    parse_korean_law_xml,
)

class KoreanObservedHistorySpan(Protocol):
    """Structural subset of an farchive ``StateSpan`` used by the index."""

    @property
    def digest(self) -> str: ...
    @property
    def observed_from(self) -> datetime: ...
    @property
    def last_metadata(self) -> Mapping[str, object]: ...


class KoreanHistoricalArchive(KoreanArchive, Protocol):
    """Read-only archive surface required for historical indexing."""

    def locators(self, pattern: str = "%") -> Sequence[str]: ...

    def history(self, locator: str) -> Sequence[KoreanObservedHistorySpan]: ...


@dataclass(frozen=True, slots=True)
class KoreanObservedRevision:
    """Compact source-plane row for one archived historical state."""

    locator: str
    observed_at: str
    archive_digest: str
    raw_sha256: str
    release_tag: str
    release_published_at: str
    identity: KoreanObservedSourceIdentity | None
    article_roots: int
    supplementary_roots: int
    annex_roots: int
    form_roots: int
    node_count: int
    finding_counts: tuple[tuple[str, int], ...]
    blocking: bool

    @property
    def revision_key(self) -> str:
        """Stable evidence key; it never uses a source/order ordinal."""

        identity_key = self.identity.root_key if self.identity else "unresolved"
        return f"{self.locator}|{identity_key}|{self.raw_sha256}|{self.observed_at}"

    @classmethod
    def from_state(
        cls,
        state: KoreanObservedState,
        *,
        observed_at: str,
        archive_digest: str,
        release_tag: str,
        release_published_at: str,
    ) -> "KoreanObservedRevision":
        finding_counts = tuple(sorted(Counter(finding.code for finding in state.findings).items()))
        return cls(
            locator=state.source_locator,
            observed_at=observed_at,
            archive_digest=archive_digest,
            raw_sha256=state.raw_sha256,
            release_tag=release_tag,
            release_published_at=release_published_at,
            identity=state.identity,
            article_roots=len(state.articles),
            supplementary_roots=len(state.supplementary),
            annex_roots=len(state.annexes),
            form_roots=len(state.forms),
            node_count=state.node_count,
            finding_counts=finding_counts,
            blocking=state.blocking,
        )

    def to_jsonable(self) -> dict[str, object]:
        return {
            "revision_key": self.revision_key,
            "locator": self.locator,
            "observed_at": self.observed_at,
            "archive_digest": self.archive_digest,
            "raw_sha256": self.raw_sha256,
            "release_tag": self.release_tag,
            "release_published_at": self.release_published_at,
            "identity": self.identity.to_jsonable() if self.identity else None,
            "article_roots": self.article_roots,
            "supplementary_roots": self.supplementary_roots,
            "annex_roots": self.annex_roots,
            "form_roots": self.form_roots,
            "node_count": self.node_count,
            "finding_counts": [
                {"code": code, "count": count} for code, count in self.finding_counts
            ],
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class KoreanObservedIndexFinding:
    """Typed accounting row for an archive/index condition."""

    code: str
    message: str
    locator: str
    source_path: str
    observed_at: str = ""
    source_snippet: str = ""
    blocking: bool = False

    def __post_init__(self) -> None:
        if not self.code or not self.message or not self.locator or not self.source_path:
            raise ValueError("KoreanObservedIndexFinding identity fields are required")
        if len(self.source_snippet) > 400:
            raise ValueError("KoreanObservedIndexFinding.source_snippet must be <= 400 characters")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "locator": self.locator,
            "source_path": self.source_path,
            "observed_at": self.observed_at,
            "source_snippet": self.source_snippet,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class KoreanObservedRevisionIndex:
    """Complete, source-only account for one historical index run."""

    pattern: str
    built_at: str
    locators_scanned: int
    spans_scanned: int
    revisions: tuple[KoreanObservedRevision, ...]
    findings: tuple[KoreanObservedIndexFinding, ...]

    @property
    def blocking(self) -> bool:
        return any(finding.blocking for finding in self.findings) or any(
            revision.blocking for revision in self.revisions
        )

    def as_summary(self) -> dict[str, object]:
        return {
            "schema": "lawvm.kr.observed_revision_index.v1",
            "pattern": self.pattern,
            "built_at": self.built_at,
            "locators_scanned": self.locators_scanned,
            "spans_scanned": self.spans_scanned,
            "revisions": len(self.revisions),
            "findings": len(self.findings),
            "blocking": self.blocking,
            "authority": "observed_source_witness_only",
            "replay_operations": 0,
        }

    def to_jsonable(self) -> dict[str, object]:
        return {
            **self.as_summary(),
            "revisions": [revision.to_jsonable() for revision in self.revisions],
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


class KoreanObservedSelectionAxis(StrEnum):
    """Explicit coordinate axes; archive time is never conflated with law time."""

    ARCHIVE_OBSERVED_AT = "archive_observed_at"
    SOURCE_PROMULGATION_DATE = "source_promulgation_date"
    SOURCE_EFFECTIVE_DATE = "source_effective_date"


class KoreanObservedSelectionStatus(StrEnum):
    """Outcome of a source-only revision selection query."""

    SELECTED = "selected"
    NOT_FOUND = "not_found"
    AMBIGUOUS = "ambiguous"
    INVALID_QUERY = "invalid_query"


@dataclass(frozen=True, slots=True)
class KoreanObservedSelectionFinding:
    """Typed selection diagnostic; it cannot authorize legal-state mutation."""

    code: str
    message: str
    axis: KoreanObservedSelectionAxis
    coordinate: str
    law_id: str
    blocking: bool = False

    def __post_init__(self) -> None:
        if not self.code or not self.message or not self.coordinate:
            raise ValueError("KoreanObservedSelectionFinding fields are required")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "axis": self.axis.value,
            "coordinate": self.coordinate,
            "law_id": self.law_id,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class KoreanObservedSelection:
    """Source-only result for one explicit law/time coordinate query."""

    axis: KoreanObservedSelectionAxis
    coordinate: str
    law_id: str
    status: KoreanObservedSelectionStatus
    candidates: tuple[KoreanObservedRevision, ...]
    selected: KoreanObservedRevision | None
    findings: tuple[KoreanObservedSelectionFinding, ...]

    @property
    def blocking(self) -> bool:
        return any(finding.blocking for finding in self.findings)

    def as_summary(self) -> dict[str, object]:
        return {
            "schema": "lawvm.kr.observed_selection.v1",
            "axis": self.axis.value,
            "coordinate": self.coordinate,
            "law_id": self.law_id,
            "status": self.status.value,
            "candidate_count": len(self.candidates),
            "selected_revision_key": self.selected.revision_key if self.selected else None,
            "findings": len(self.findings),
            "blocking": self.blocking,
            "authority": "observed_source_witness_only",
            "replay_operations": 0,
        }

    def to_jsonable(self) -> dict[str, object]:
        return {
            **self.as_summary(),
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "selected": self.selected.to_jsonable() if self.selected else None,
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


@dataclass(frozen=True, slots=True)
class _SelectionCoordinate:
    value: date | datetime
    normalized: str


def _parse_selection_coordinate(
    axis: KoreanObservedSelectionAxis,
    coordinate: str,
    *,
    law_id: str,
) -> tuple[_SelectionCoordinate | None, KoreanObservedSelectionFinding | None]:
    if axis is KoreanObservedSelectionAxis.ARCHIVE_OBSERVED_AT:
        try:
            parsed = datetime.fromisoformat(coordinate)
        except ValueError:
            parsed = None
        if parsed is None or parsed.tzinfo is None:
            return None, KoreanObservedSelectionFinding(
                code="kr.observe.selection.coordinate_unparseable",
                message="archive_observed_at requires an ISO-8601 timestamp with timezone",
                axis=axis,
                coordinate=coordinate,
                law_id=law_id,
                blocking=True,
            )
        normalized = parsed.astimezone(UTC).isoformat()
        return _SelectionCoordinate(value=parsed.astimezone(UTC), normalized=normalized), None
    try:
        if len(coordinate) == 8 and coordinate.isdigit():
            parsed_date = date(
                int(coordinate[0:4]),
                int(coordinate[4:6]),
                int(coordinate[6:8]),
            )
        else:
            parsed_date = date.fromisoformat(coordinate)
    except ValueError:
        parsed_date = None
    if parsed_date is None:
        return None, KoreanObservedSelectionFinding(
            code="kr.observe.selection.coordinate_unparseable",
            message="source date coordinate must be YYYYMMDD or YYYY-MM-DD",
            axis=axis,
            coordinate=coordinate,
            law_id=law_id,
            blocking=True,
        )
    return _SelectionCoordinate(value=parsed_date, normalized=parsed_date.isoformat()), None


def _revision_coordinate(
    revision: KoreanObservedRevision,
    axis: KoreanObservedSelectionAxis,
) -> date | datetime | None:
    if axis is KoreanObservedSelectionAxis.ARCHIVE_OBSERVED_AT:
        try:
            parsed = datetime.fromisoformat(revision.observed_at)
        except ValueError:
            return None
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    if revision.identity is None:
        return None
    raw = (
        revision.identity.promulgation_date
        if axis is KoreanObservedSelectionAxis.SOURCE_PROMULGATION_DATE
        else revision.identity.effective_date
    )
    if not raw:
        return None
    try:
        if len(raw) == 8 and raw.isdigit():
            return date(int(raw[0:4]), int(raw[4:6]), int(raw[6:8]))
        return date.fromisoformat(raw)
    except ValueError:
        return None


def select_observed_revision(
    index: KoreanObservedRevisionIndex,
    *,
    law_id: str,
    axis: KoreanObservedSelectionAxis,
    coordinate: str,
) -> KoreanObservedSelection:
    """Select one source revision without creating a legal-state snapshot.

    A same-coordinate tie is deliberately ambiguous even when one row was
    observed later: source history and legal effective time are separate axes,
    and Python iteration order must not choose a legal winner.
    """

    findings: list[KoreanObservedSelectionFinding] = []
    if not law_id:
        findings.append(
            KoreanObservedSelectionFinding(
                code="kr.observe.selection.law_id_missing",
                message="selection requires an exact law_id",
                axis=axis,
                coordinate=coordinate or "(empty)",
                law_id=law_id,
                blocking=True,
            )
        )
        return KoreanObservedSelection(
            axis=axis,
            coordinate=coordinate,
            law_id=law_id,
            status=KoreanObservedSelectionStatus.INVALID_QUERY,
            candidates=(),
            selected=None,
            findings=tuple(findings),
        )
    parsed_query, query_finding = _parse_selection_coordinate(axis, coordinate, law_id=law_id)
    if query_finding is not None or parsed_query is None:
        return KoreanObservedSelection(
            axis=axis,
            coordinate=coordinate,
            law_id=law_id,
            status=KoreanObservedSelectionStatus.INVALID_QUERY,
            candidates=(),
            selected=None,
            findings=(query_finding,) if query_finding is not None else (),
        )
    candidates = tuple(
        revision
        for revision in index.revisions
        if revision.identity is not None and revision.identity.law_id == law_id
    )
    eligible: list[tuple[KoreanObservedRevision, date | datetime]] = []
    for revision in candidates:
        value = _revision_coordinate(revision, axis)
        if value is None:
            findings.append(
                KoreanObservedSelectionFinding(
                    code="kr.observe.selection.candidate_coordinate_missing",
                    message="candidate lacks a parseable coordinate on the requested selection axis",
                    axis=axis,
                    coordinate=parsed_query.normalized,
                    law_id=law_id,
                    blocking=False,
                )
            )
        elif value <= parsed_query.value:
            eligible.append((revision, value))
    if not eligible:
        findings.append(
            KoreanObservedSelectionFinding(
                code="kr.observe.selection.no_eligible_revision",
                message="no source revision for law_id is at or before the requested coordinate",
                axis=axis,
                coordinate=parsed_query.normalized,
                law_id=law_id,
                blocking=False,
            )
        )
        return KoreanObservedSelection(
            axis=axis,
            coordinate=parsed_query.normalized,
            law_id=law_id,
            status=KoreanObservedSelectionStatus.NOT_FOUND,
            candidates=candidates,
            selected=None,
            findings=tuple(findings),
        )
    latest_value = max(value for _, value in eligible)
    latest = tuple(revision for revision, value in eligible if value == latest_value)
    if len(latest) != 1:
        findings.append(
            KoreanObservedSelectionFinding(
                code="kr.observe.selection.ambiguous_same_moment",
                message="multiple source revisions share the latest eligible coordinate",
                axis=axis,
                coordinate=parsed_query.normalized,
                law_id=law_id,
                blocking=True,
            )
        )
        return KoreanObservedSelection(
            axis=axis,
            coordinate=parsed_query.normalized,
            law_id=law_id,
            status=KoreanObservedSelectionStatus.AMBIGUOUS,
            candidates=candidates,
            selected=None,
            findings=tuple(findings),
        )
    return KoreanObservedSelection(
        axis=axis,
        coordinate=parsed_query.normalized,
        law_id=law_id,
        status=KoreanObservedSelectionStatus.SELECTED,
        candidates=candidates,
        selected=latest[0],
        findings=tuple(findings),
    )


@dataclass(frozen=True, slots=True)
class _HistoricalSource:
    locator: str
    span: KoreanObservedHistorySpan


def _metadata_text(metadata: Mapping[str, object], key: str) -> str:
    value = metadata.get(key)
    return value if isinstance(value, str) else ""


def _span_observed_at(span: KoreanObservedHistorySpan) -> str:
    return span.observed_from.astimezone(UTC).isoformat()


def _index_finding_from_state(state: KoreanObservedState) -> tuple[KoreanObservedIndexFinding, ...]:
    return tuple(
        KoreanObservedIndexFinding(
            code=finding.code,
            message=finding.message,
            locator=state.source_locator,
            source_path=finding.source_path,
            observed_at=state.observed_at,
            source_snippet=finding.source_snippet,
            blocking=finding.blocking,
        )
        for finding in state.findings
    )


def build_observed_revision_index(
    archive: KoreanHistoricalArchive,
    *,
    pattern: str = "kr://legalize/cache/detail/%.xml",
    mst: str | None = None,
    max_locators: int | None = None,
    max_revisions: int | None = None,
    built_at: str | None = None,
) -> KoreanObservedRevisionIndex:
    """Build an oldest-first index without promoting source rows to replay.

    ``max_locators`` bounds the locator inventory before history expansion;
    ``max_revisions`` bounds the globally oldest historical spans after all
    selected locator histories have been collected.  Both are explicit bounds,
    never implicit truncation.
    """

    if max_locators is not None and max_locators < 0:
        raise ValueError("max_locators must be non-negative or None")
    if max_revisions is not None and max_revisions < 0:
        raise ValueError("max_revisions must be non-negative or None")
    locators = sorted(str(locator) for locator in archive.locators(pattern))
    if max_locators is not None:
        locators = locators[:max_locators]
    sources = [
        _HistoricalSource(locator=locator, span=span)
        for locator in locators
        for span in archive.history(locator)
    ]
    sources.sort(key=lambda item: (item.span.observed_from, item.locator, item.span.digest))
    if max_revisions is not None:
        sources = sources[:max_revisions]

    revisions: list[KoreanObservedRevision] = []
    findings: list[KoreanObservedIndexFinding] = []
    for source in sources:
        observed_at = _span_observed_at(source.span)
        raw = archive.get(source.locator, at=source.span.observed_from)
        if raw is None:
            findings.append(
                KoreanObservedIndexFinding(
                    code="kr.observe.index_source_missing",
                    message="historical farchive span has no readable source bytes",
                    locator=source.locator,
                    source_path=source.locator,
                    observed_at=observed_at,
                    blocking=True,
                )
            )
            continue
        state = parse_korean_law_xml(
            raw,
            source_locator=source.locator,
            mst=mst,
            observed_at=observed_at,
        )
        if state.raw_sha256 != source.span.digest:
            findings.append(
                KoreanObservedIndexFinding(
                    code="kr.observe.index_digest_mismatch",
                    message="historical span digest differs from parsed source bytes",
                    locator=source.locator,
                    source_path=source.locator,
                    observed_at=observed_at,
                    source_snippet=f"span={source.span.digest} raw={state.raw_sha256}",
                    blocking=True,
                )
            )
        revisions.append(
            KoreanObservedRevision.from_state(
                state,
                observed_at=observed_at,
                archive_digest=source.span.digest,
                release_tag=_metadata_text(source.span.last_metadata, "release_tag"),
                release_published_at=_metadata_text(source.span.last_metadata, "release_published_at"),
            )
        )
        findings.extend(_index_finding_from_state(state))
    return KoreanObservedRevisionIndex(
        pattern=pattern,
        built_at=built_at or datetime.now(UTC).isoformat(),
        locators_scanned=len(locators),
        spans_scanned=len(sources),
        revisions=tuple(revisions),
        findings=tuple(findings),
    )


def observed_revision_index_manifest_bytes(index: KoreanObservedRevisionIndex) -> bytes:
    """Serialize the compact index dossier; source XML remains in farchive."""

    return json.dumps(
        index.to_jsonable(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def main(args: Namespace) -> None:
    """CLI entry point for a bounded historical observed-state index."""

    from farchive import Farchive

    db_path = Path(str(args.db))
    if not db_path.exists():
        print(f"error: Korean farchive does not exist: {db_path}", file=sys.stderr)
        raise SystemExit(2)
    max_locators_value = int(args.max_locators)
    max_revisions_value = int(args.max_revisions)
    raw_archive = Farchive(db_path, readonly=True)
    archive = cast(KoreanHistoricalArchive, raw_archive)
    try:
        index = build_observed_revision_index(
            archive,
            pattern=str(args.pattern),
            mst=str(args.mst) or None,
            max_locators=max_locators_value or None,
            max_revisions=max_revisions_value or None,
        )
    finally:
        raw_archive.close()
    if bool(args.store_manifest):
        from farchive import Farchive as WritableFarchive

        run_id = str(args.run_id) or datetime.now(UTC).strftime(
            "kr-observed-index-%Y%m%dT%H%M%SZ"
        )
        manifest_locator = f"kr://runs/{run_id}/korean-observed-revision-index.json"
        writable = WritableFarchive(db_path, readonly=False)
        try:
            writable.store(
                manifest_locator,
                observed_revision_index_manifest_bytes(index),
                observed_at=datetime.now(UTC),
                storage_class="json",
                series_key="kr://runs/korean-observed-revision-index",
                metadata={
                    "schema": "lawvm.kr.observed_revision_index.v1",
                    "pattern": index.pattern,
                    "run_id": run_id,
                    "authority": "observed_source_witness_only",
                },
            )
        finally:
            writable.close()
    selection_requested = bool(args.select_law_id or args.select_axis or args.select_coordinate)
    selection = None
    if selection_requested:
        if not (args.select_law_id and args.select_axis and args.select_coordinate):
            print(
                "error: --select-law-id, --select-axis, and --select-coordinate must be supplied together",
                file=sys.stderr,
            )
            raise SystemExit(2)
        selection = select_observed_revision(
            index,
            law_id=str(args.select_law_id),
            axis=KoreanObservedSelectionAxis(str(args.select_axis)),
            coordinate=str(args.select_coordinate),
        )
    if bool(args.json):
        output: dict[str, object] = index.to_jsonable()
        if selection is not None:
            output["selection"] = selection.to_jsonable()
        print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    else:
        for key, value in index.as_summary().items():
            print(f"{key}={value}")
        if selection is not None:
            for key, value in selection.as_summary().items():
                print(f"selection.{key}={value}")
    if index.blocking:
        raise SystemExit(1)
    if selection is not None and selection.blocking:
        raise SystemExit(1)
