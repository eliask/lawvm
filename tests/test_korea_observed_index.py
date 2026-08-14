"""Tests for the historical Korean observed-source revision index."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from lawvm.korea.observed_index import (
    KoreanHistoricalArchive,
    KoreanObservedSelectionAxis,
    KoreanObservedSelectionStatus,
    build_observed_revision_index,
    observed_revision_index_manifest_bytes,
    select_observed_revision,
)
from tests.test_korea_observed_state import CORPUS_WITNESS_XML


@dataclass(frozen=True, slots=True)
class FakeSpan:
    digest: str
    observed_from: datetime
    last_metadata: dict[str, object]


class FakeHistoricalArchive:
    def __init__(self, rows: dict[str, tuple[FakeSpan, bytes]]) -> None:
        self._rows = rows

    def locators(self, pattern: str = "%") -> list[str]:
        del pattern
        return list(self._rows)

    def history(self, locator: str) -> list[FakeSpan]:
        row = self._rows.get(locator)
        return [row[0]] if row is not None else []

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None:
        del at
        row = self._rows.get(locator)
        return row[1] if row is not None else None


def _span(day: int, raw: bytes, release_tag: str) -> FakeSpan:
    return FakeSpan(
        digest=hashlib.sha256(raw).hexdigest(),
        observed_from=datetime(2026, 8, day, tzinfo=UTC),
        last_metadata={"release_tag": release_tag, "release_published_at": f"2026-08-{day:02d}T00:00:00Z"},
    )


def test_index_is_oldest_first_and_remains_observed_only() -> None:
    older = CORPUS_WITNESS_XML
    newer = CORPUS_WITNESS_XML.replace(b"15639", b"15640", 1)
    archive = FakeHistoricalArchive(
        {
            "kr://detail/newer.xml": (_span(2, newer, "cache-new"), newer),
            "kr://detail/older.xml": (_span(1, older, "cache-old"), older),
        }
    )

    index = build_observed_revision_index(
        cast(KoreanHistoricalArchive, archive),
        pattern="kr://detail/%.xml",
        mst="253527",
    )

    assert [revision.locator for revision in index.revisions] == [
        "kr://detail/older.xml",
        "kr://detail/newer.xml",
    ]
    assert index.revisions[0].release_tag == "cache-old"
    assert index.revisions[0].identity is not None
    assert index.revisions[0].identity.promulgation_number == "15639"
    assert index.as_summary()["authority"] == "observed_source_witness_only"
    assert index.as_summary()["replay_operations"] == 0
    assert not index.blocking


def test_index_bound_selects_oldest_revision_explicitly() -> None:
    raw = CORPUS_WITNESS_XML
    archive = FakeHistoricalArchive(
        {
            "kr://detail/newer.xml": (_span(2, raw, "new"), raw),
            "kr://detail/older.xml": (_span(1, raw, "old"), raw),
        }
    )

    index = build_observed_revision_index(
        cast(KoreanHistoricalArchive, archive),
        max_revisions=1,
        mst="253527",
    )

    assert index.locators_scanned == 2
    assert index.spans_scanned == 1
    assert len(index.revisions) == 1
    assert index.revisions[0].release_tag == "old"


def test_index_accounts_for_missing_historical_bytes() -> None:
    raw = CORPUS_WITNESS_XML
    span = _span(1, raw, "missing")
    archive = FakeHistoricalArchive({"kr://detail/missing.xml": (span, b"")})
    # The fake returns an empty byte string, which is still a source read and
    # therefore becomes an XML-invalid observed revision rather than vanishing.
    index = build_observed_revision_index(cast(KoreanHistoricalArchive, archive), mst="253527")

    assert len(index.revisions) == 1
    assert index.revisions[0].blocking
    assert any(finding.code == "kr.observe.xml_invalid" for finding in index.findings)


def test_index_manifest_is_compact_json_dossier() -> None:
    raw = CORPUS_WITNESS_XML
    archive = FakeHistoricalArchive({"kr://detail/one.xml": (_span(1, raw, "one"), raw)})
    index = build_observed_revision_index(cast(KoreanHistoricalArchive, archive), mst="253527")

    manifest = observed_revision_index_manifest_bytes(index).decode("utf-8")

    assert '"schema":"lawvm.kr.observed_revision_index.v1"' in manifest
    assert '"authority":"observed_source_witness_only"' in manifest
    assert '"replay_operations":0' in manifest


def test_selection_keeps_archive_and_source_date_axes_distinct() -> None:
    older = CORPUS_WITNESS_XML
    newer = CORPUS_WITNESS_XML.replace(
        "<공포일자>19980219</공포일자>".encode("utf-8"),
        "<공포일자>19980220</공포일자>".encode("utf-8"),
        1,
    )
    archive = FakeHistoricalArchive(
        {
            "kr://detail/newer.xml": (_span(2, newer, "new"), newer),
            "kr://detail/older.xml": (_span(1, older, "old"), older),
        }
    )
    index = build_observed_revision_index(cast(KoreanHistoricalArchive, archive), mst="253527")

    archive_selection = select_observed_revision(
        index,
        law_id="002252",
        axis=KoreanObservedSelectionAxis.ARCHIVE_OBSERVED_AT,
        coordinate="2026-08-01T12:00:00+00:00",
    )
    source_selection = select_observed_revision(
        index,
        law_id="002252",
        axis=KoreanObservedSelectionAxis.SOURCE_PROMULGATION_DATE,
        coordinate="19980220",
    )

    assert archive_selection.status is KoreanObservedSelectionStatus.SELECTED
    assert archive_selection.selected is not None
    assert archive_selection.selected.release_tag == "old"
    assert source_selection.status is KoreanObservedSelectionStatus.SELECTED
    assert source_selection.selected is not None
    assert source_selection.selected.release_tag == "new"
    assert archive_selection.as_summary()["replay_operations"] == 0


def test_selection_does_not_resolve_same_moment_ties_or_bad_coordinates() -> None:
    raw = CORPUS_WITNESS_XML
    same_time = _span(1, raw, "same")
    archive = FakeHistoricalArchive(
        {
            "kr://detail/a.xml": (same_time, raw),
            "kr://detail/b.xml": (same_time, raw),
        }
    )
    index = build_observed_revision_index(cast(KoreanHistoricalArchive, archive), mst="253527")

    tied = select_observed_revision(
        index,
        law_id="002252",
        axis=KoreanObservedSelectionAxis.ARCHIVE_OBSERVED_AT,
        coordinate="2026-08-02T00:00:00+00:00",
    )
    invalid = select_observed_revision(
        index,
        law_id="002252",
        axis=KoreanObservedSelectionAxis.ARCHIVE_OBSERVED_AT,
        coordinate="not-a-timestamp",
    )

    assert tied.status is KoreanObservedSelectionStatus.AMBIGUOUS
    assert tied.selected is None
    assert tied.blocking
    assert invalid.status is KoreanObservedSelectionStatus.INVALID_QUERY
    assert invalid.blocking
