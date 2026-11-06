"""Synthetic checks for consolidated-selection identity and unread member bytes."""

import datetime as dt
from pathlib import Path

from lawvm.finland.archive_store import ArchiveCorpusStore
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.consolidated_store import (
    CachedConsolidatedArtifact,
    SelectionProvenance,
    pin_selection_as_of,
    select_cached_consolidated_artifact,
    select_cached_consolidated_path_index,
)
from lawvm.finland.corpus import (
    _clear_consolidated_selection_memos,
    get_consolidated_oracle_context,
    get_oracle_path,
)
from lawvm.finland.transparent_store import TransparentCorpusStore


def _member_xml(sid: str, version: str) -> bytes:
    year, number = sid.split("/", 1)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta>
      <identification>
        <FRBRWork>
          <FRBRthis value="/akn/fi/act/statute-consolidated/{year}/{number}/fin@{version}/!main"/>
        </FRBRWork>
        <FRBRExpression>
          <FRBRlanguage language="fin"/>
          <FRBRversionNumber value="{version}"/>
        </FRBRExpression>
        <FRBRManifestation>
          <FRBRdate name="dateConsolidated" date="2024-01-02"/>
        </FRBRManifestation>
      </identification>
    </meta>
    <body><section eId="sec_1"><num>1</num><content><p>{version}</p></content></section></body>
  </act>
</akomaNtoso>
""".encode()


class _Members:
    def __init__(self, blobs: dict[str, bytes | None], locators: list[str]) -> None:
        self._blobs = blobs
        self._locators = locators
        self.gets: list[str] = []

    def locators(self, pattern: str = "%") -> list[str]:
        del pattern
        return list(self._locators)

    def get(self, url: str) -> bytes | None:
        self.gets.append(url)
        if url not in self._blobs:
            return None
        return self._blobs[url]

    def fetch(self, url: str, max_age_hours: float | None = None) -> bytes | None:
        del max_age_hours
        return self.get(url)

    def close(self) -> None:
        return None


def test_archive_max_version_reads_do_not_decompress_losers() -> None:
    low = "finlex://sd-cons/2002/738/fin@20240001/main.xml"
    high = "finlex://sd-cons/2002/738/fin@20250001/main.xml"
    archive = _Members({low: b"low", high: b"high"}, [low, high])
    store = ArchiveCorpusStore(archive)

    assert store.read_oracle("2002/738") == b"high"
    assert archive.gets == [high]

    low_pdf = "finlex://sd-cons/2002/738/fin@20240001/media/corrigenda/note.pdf"
    high_pdf = "finlex://sd-cons/2002/738/fin@20250001/media/corrigenda/note.pdf"
    pdfs = _Members({low_pdf: b"low-pdf", high_pdf: b"high-pdf"}, [low_pdf, high_pdf])
    pdf_store = ArchiveCorpusStore(pdfs)
    assert pdf_store.read_corrigendum_media("2002/738", "note.pdf") == b"high-pdf"
    assert pdfs.gets == [high_pdf]

    low_att = "finlex://sd-cons/2002/738/fin@20240001/media/note.pdf"
    high_att = "finlex://sd-cons/2002/738/fin@20250001/media/note.pdf"
    attachments = _Members({low_att: b"low-att", high_att: b"high-att"}, [low_att, high_att])
    attachment_store = ArchiveCorpusStore(attachments)
    assert attachment_store.read_attachment_media("2002/738", "note.pdf") == b"high-att"
    assert attachments.gets == [high_att]


def test_archive_max_version_falls_through_when_the_newer_member_is_absent() -> None:
    low = "finlex://sd-cons/2002/738/fin@20240001/main.xml"
    high = "finlex://sd-cons/2002/738/fin@20250001/main.xml"
    archive = _Members({low: b"low", high: None}, [high, low])
    store = ArchiveCorpusStore(archive)

    assert store.read_oracle("2002/738") == b"low"
    assert archive.gets == [high, low]


def test_transparent_media_reads_do_not_decompress_losers() -> None:
    low_pdf = "finlex://sd-cons/2002/738/fin@20240001/media/corrigenda/note.pdf"
    high_pdf = "finlex://sd-cons/2002/738/fin@20250001/media/corrigenda/note.pdf"
    pdfs = _Members({low_pdf: b"low-pdf", high_pdf: b"high-pdf"}, [low_pdf, high_pdf])
    store = TransparentCorpusStore(pdfs, cache_only=True)
    assert store.read_corrigendum_media("2002/738", "note.pdf") == b"high-pdf"
    assert pdfs.gets == [high_pdf]

    low_att = "finlex://sd-cons/2002/738/fin@20240001/media/note.pdf"
    high_att = "finlex://sd-cons/2002/738/fin@20250001/media/note.pdf"
    attachments = _Members({low_att: b"low-att", high_att: b"high-att"}, [low_att, high_att])
    attachment_store = TransparentCorpusStore(attachments, cache_only=True)
    assert attachment_store.read_attachment_media("2002/738", "note.pdf") == b"high-att"
    assert attachments.gets == [high_att]


def test_path_index_and_listing_do_not_retain_member_bytes(monkeypatch) -> None:
    sid = "2014/1429"
    low = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    high = "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
    payloads: dict[str, bytes | None] = {
        low: _member_xml(sid, "20240012"),
        high: _member_xml(sid, "20250001"),
    }
    archive = _Members(payloads, [low, high])
    constructed: list[bytes] = []
    real = CachedConsolidatedArtifact

    def spy(*args, **kwargs):
        del args
        constructed.append(kwargs["xml"])
        return real(**kwargs)

    monkeypatch.setattr(
        "lawvm.finland.consolidated_store.CachedConsolidatedArtifact",
        spy,
    )

    index = select_cached_consolidated_path_index(archive)
    assert index[sid] == "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
    assert constructed == [b"", b""]

    constructed.clear()
    selected = select_cached_consolidated_artifact(archive, sid)
    assert selected is not None
    assert selected.canonical_locator == index[sid]
    assert selected.xml == payloads[high]
    assert constructed == [b"", b""]


def test_second_pin_does_not_reuse_the_first_pit_locator(monkeypatch) -> None:
    calls: list[str] = []

    def fake_select(archive, sid, selector=None, lang="fin"):
        del archive, selector, lang
        calls.append(sid)
        locator = f"loc-{len(calls)}"
        return CachedConsolidatedArtifact(
            sid=sid,
            locator=locator,
            canonical_locator=locator,
            xml=b"<xml/>",
            version_tag=f"2024000{len(calls)}",
            date_consolidated=None,
        )

    monkeypatch.setattr(
        "lawvm.finland.transparent_store.select_cached_consolidated_artifact",
        fake_select,
    )

    class _Present:
        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return []

        def get(self, url: str) -> bytes:
            del url
            return b"<xml/>"

    store = TransparentCorpusStore(_Present(), cache_only=True)
    selector = ConsolidatedArtifactSelector.bench_comparable()
    previous = pin_selection_as_of(dt.date(2020, 1, 1))
    try:
        first = store._cached_selected_pit("2002", "738", selector)
        again = store._cached_selected_pit("2002", "738", selector)
        assert first is not None and again is not None
        assert again[2] == first[2] == "loc-1"
        assert len(calls) == 1
        pin_selection_as_of(dt.date(2024, 6, 1))
        second = store._cached_selected_pit("2002", "738", selector)
        assert second is not None
        assert second[2] == "loc-2"
        assert len(calls) == 2
    finally:
        pin_selection_as_of(previous)


def test_source_refresh_and_fingerprint_do_not_reuse_the_old_locator(
    monkeypatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def fake_select(archive, statute_id, selector=None, lang="fin", as_of=None):
        del archive, selector, lang, as_of
        calls.append(statute_id)
        locator = f"loc-{len(calls)}"
        artifact = CachedConsolidatedArtifact(
            sid=statute_id,
            locator=locator,
            canonical_locator=locator,
            xml=_member_xml(statute_id, "20240001"),
            version_tag="20240001",
            date_consolidated=dt.date(2024, 1, 2),
        )
        return artifact, SelectionProvenance(selector_mode="latest_cached_editorial")

    monkeypatch.setattr(
        "lawvm.finland.corpus.select_cached_consolidated_artifact_with_info",
        fake_select,
    )
    path = tmp_path / "finlex.farchive"
    path.write_bytes(b"v1")

    class _Archive:
        def __init__(self) -> None:
            self.path = path

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return ["finlex://sd-cons/2002/738/fin@20240001/main.xml"]

        def get(self, url: str) -> bytes:
            del url
            return b"<xml/>"

    store = TransparentCorpusStore(_Archive(), cache_only=True)
    _clear_consolidated_selection_memos(store)
    try:
        assert get_oracle_path("2002/738", corpus=store) == "loc-1"
        assert get_oracle_path("2002/738", corpus=store) == "loc-1"
        assert get_consolidated_oracle_context("2002/738", corpus=store).locator == "loc-2"
        assert len(calls) == 2
        monkeypatch.setattr(store, "_fetch_source_xml", lambda sid: b"source")
        assert store.refresh_source("2002/738") == b"source"
        assert get_oracle_path("2002/738", corpus=store) == "loc-3"
        assert get_consolidated_oracle_context("2002/738", corpus=store).locator == "loc-4"
        monkeypatch.setattr(
            "lawvm.finland.transparent_store.fetch_latest_consolidated",
            lambda year, num: (None, ""),
        )
        assert store._refresh_oracle("2002/738") is None
        assert get_oracle_path("2002/738", corpus=store) == "loc-5"
        path.write_bytes(b"v1-changed")
        assert get_oracle_path("2002/738", corpus=store) == "loc-6"
    finally:
        _clear_consolidated_selection_memos(store)


def test_path_index_follows_archive_fingerprint(tmp_path: Path) -> None:
    sid = "2014/1429"
    low = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    high = "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
    payloads = {
        low: _member_xml(sid, "20240012"),
        high: _member_xml(sid, "20250001"),
    }
    path = tmp_path / "finlex.farchive"
    path.write_bytes(b"v1")

    class _Archive:
        def __init__(self) -> None:
            self.path = path
            self.hide_high = False
            self.locator_calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            self.locator_calls += 1
            return [low, high]

        def get(self, url: str) -> bytes | None:
            if url == high and self.hide_high:
                return None
            return payloads.get(url)

    archive = _Archive()
    store = TransparentCorpusStore(archive, cache_only=True)
    _clear_consolidated_selection_memos(store)
    try:
        from lawvm.finland.corpus import _selected_consolidated_path_by_statute

        first = _selected_consolidated_path_by_statute(store)
        second = _selected_consolidated_path_by_statute(store)
        assert first[sid] == second[sid] == "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
        calls_after_hit = archive.locator_calls
        assert _selected_consolidated_path_by_statute(store)[sid] == first[sid]
        assert archive.locator_calls == calls_after_hit
        archive.hide_high = True
        path.write_bytes(b"v1-changed")
        third = _selected_consolidated_path_by_statute(store)
        assert third[sid] == "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
        assert archive.locator_calls > calls_after_hit
    finally:
        _clear_consolidated_selection_memos(store)


def test_freshness_report_matches_version_ids_without_reading_siblings(tmp_path: Path) -> None:
    from farchive import Farchive

    from lawvm.corpus_store import oracle_url

    sid = "2002/738"
    low = oracle_url(sid, version="20240001")
    high = oracle_url(sid, version="20250001")
    path = tmp_path / "fresh.farchive"
    inner = Farchive(path, readonly=False)
    inner.store(low, _member_xml(sid, "20240001"), storage_class="xml")
    inner.store(high, _member_xml(sid, "20250001"), storage_class="xml")

    class _Counting:
        def __init__(self) -> None:
            self.path = path
            self.gets: list[str] = []

        def get(self, url: str) -> bytes | None:
            self.gets.append(url)
            return inner.get(url)

        def locators(self, pattern: str = "%") -> list[str]:
            return inner.locators(pattern)

        def has(self, url: str, *, max_age_hours: float = float("inf")) -> bool:
            return inner.has(url, max_age_hours=max_age_hours)

        def store(
            self,
            url: str,
            data: bytes,
            *,
            observed_at: dt.datetime | None = None,
            storage_class: str | None = None,
            series_key: str | None = None,
            metadata: dict[str, str] | None = None,
        ) -> None:
            inner.store(
                url,
                data,
                observed_at=observed_at,
                storage_class=storage_class,
                series_key=series_key,
                metadata=metadata,
            )

        @property
        def _conn(self):
            return inner._conn

        def close(self) -> None:
            inner.close()

    archive = _Counting()
    store = TransparentCorpusStore(archive, cache_only=True)
    try:
        assert store.read_oracle(sid) == _member_xml(sid, "20250001")
        archive.gets.clear()
        report = store.freshness_report(sids=[sid])
        assert report.rows[0].source == "api_pit"
        assert report.rows[0].pit_version == "20250001"
        assert low not in archive.gets
        assert archive.gets == [high]
    finally:
        archive.close()
