"""Interaction-review cache and regex regressions (2026-10-30).

Synthetic isolation for the owned fixes. Timing bounds are hostile controls
for the rewritten classifiers, not corpus coverage.
"""


import datetime as dt
import hashlib
import time
from pathlib import Path
from typing import cast

import lxml.etree as etree
import pytest

from lawvm.core.semantic_stream_store import (
    SemanticStoreError,
    SemanticStreamStore,
)
from lawvm.finland.amendment_selection import amendment_children_by_parent
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.consolidated_store import SelectionProvenance, pin_selection_as_of
from lawvm.finland.corpus import (
    CorpusStore,
    _SELECTED_CONSOLIDATED_LOCATOR_CACHE,
    _SELECTED_CONSOLIDATED_PATH_INDEX_CACHE,
    _clear_selected_consolidated_locator_cache_for_tests,
    _consolidated_selector_cache_key,
    _selected_consolidated_locator_and_provenance_for_statute,
    _selected_consolidated_path_by_statute,
    get_consolidated_oracle_context,
)
from lawvm.finland.metadata import (
    _TEMPORARY_TITLE_SCOPED_SECTION_RE,
    _TEMPORARY_TITLE_SECTION_LABEL_RE,
    _norm_num_token,
    _separate_commencement_witness_index,
    _separate_commencement_witnesses_for_target,
    clear_separate_commencement_witness_cache,
    get_johtolause,
)
from lawvm.finland.oracle_comparison import _VALUE_ITEM_RE
from lawvm.finland.scope import (
    _chapter_chunk_mentions_section_label,
    _lettered_range_covers,
    _scope_section_pattern,
)
from lawvm.new_zealand.corpus_cache import CorpusRunCache

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_HOSTILE_BUDGET_S = 0.2


def _xml(fragment: str) -> bytes:
    return f'<act xmlns="{_AKN_NS}">{fragment}</act>'.encode()


def _title_labels(title: str) -> set[str]:
    labels: set[str] = set()
    for match in _TEMPORARY_TITLE_SCOPED_SECTION_RE.finditer(title):
        for sec_str in _TEMPORARY_TITLE_SECTION_LABEL_RE.findall(match.group(1)):
            labels.add(_norm_num_token(sec_str.strip()))
    labels.discard("")
    return labels


def test_value_item_classifier_matches_currency_and_does_not_hang() -> None:
    assert _VALUE_ITEM_RE.search("päiväpalkka mk") is not None
    assert _VALUE_ITEM_RE.search("12 €") is not None
    hostile = "12 345 " * 2000
    started = time.perf_counter()
    assert _VALUE_ITEM_RE.search(hostile) is None
    assert _VALUE_ITEM_RE.search(hostile + "€") is not None
    assert _VALUE_ITEM_RE.search("1" * 20000) is None
    assert time.perf_counter() - started < _HOSTILE_BUDGET_S


def test_temporary_title_section_list_is_bounded_and_keeps_real_titles() -> None:
    assert _title_labels("6 ja 12 §:n väliaikaisesta muuttamisesta") == {"6", "12"}
    assert _title_labels(
        "Laki yleisestä asumistuesta annetun lain 25 §:n muuttamisesta "
        "ja 51 §:n väliaikaisesta muuttamisesta"
    ) == {"51"}
    assert _title_labels("6, 12 ja 13 §:n väliaikaisesta muuttamisesta") == {"6", "12", "13"}
    hostile = ("1 ja " * 80) + "loppu"
    started = time.perf_counter()
    assert _title_labels(hostile) == set()
    assert _title_labels(("1 " * 200) + "ei päättyä") == set()
    assert time.perf_counter() - started < _HOSTILE_BUDGET_S


def test_title_scoped_temporary_target_still_extracts_ja_list() -> None:
    from lawvm.finland.metadata import _temporary_section_expiry_override

    tree = etree.fromstring(
        """
        <doc>
          <preface><p><docTitle>Laki 6 ja 12 §:n väliaikaisesta muuttamisesta</docTitle></p></preface>
          <body>
            <hcontainer name="entryIntoForce">
              <content>
                <p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2023 ja on voimassa 31 päivään joulukuuta 2023.</p>
              </content>
            </hcontainer>
          </body>
        </doc>
        """.encode()
    )
    override = _temporary_section_expiry_override(tree, "2022/1")
    assert override is not None
    assert override.labels == {"6", "12"}
    assert override.expiry == dt.date(2023, 12, 31)


def test_scope_label_patterns_are_compiled_once() -> None:
    chunk = " uusine 145 a―145 f §:ineen"
    assert _lettered_range_covers(chunk, "145", "c") is True
    assert _lettered_range_covers(" uusine 145 a―f §:ineen", "145", "d") is True
    before = _scope_section_pattern.cache_info().hits
    assert _chapter_chunk_mentions_section_label("muutetaan 5 §", "5") is True
    assert _chapter_chunk_mentions_section_label("muutetaan 5 §", "5") is True
    assert _scope_section_pattern.cache_info().hits > before


def test_nz_parse_cache_misses_when_bytes_differ() -> None:
    from lawvm.new_zealand.source_tree import (
        NZSourceDocument,
        _parse_nz_source_document_uncached,
    )

    seen: list[bytes] = []

    def parser(
        xml_bytes: bytes, *, xml_locator: str, version_id: str
    ) -> NZSourceDocument:
        seen.append(xml_bytes)
        return _parse_nz_source_document_uncached(
            xml_bytes, xml_locator=xml_locator, version_id=version_id
        )

    cache = CorpusRunCache()
    first = cache.parse_document(b"<a/>", xml_locator="loc", version_id="v1", parser=parser)
    second = cache.parse_document(b"<b/>", xml_locator="loc", version_id="v1", parser=parser)
    third = cache.parse_document(b"<b/>", xml_locator="loc", version_id="v1", parser=parser)
    assert isinstance(first, NZSourceDocument)
    assert isinstance(second, NZSourceDocument)
    assert first is not second
    assert third is second
    assert seen == [b"<a/>", b"<b/>"]
    empty_a = cache.parse_document(b"<a/>", xml_locator="", version_id="v1", parser=parser)
    empty_b = cache.parse_document(b"<a/>", xml_locator="", version_id="v1", parser=parser)
    assert empty_a == empty_b
    assert empty_a is not empty_b


def test_memory_semantic_store_persists_inside_one_instance() -> None:
    from datetime import UTC, datetime

    def clock() -> datetime:
        return datetime(2026, 8, 20, 14, 30, 45, tzinfo=UTC)

    payload = b"memory-record"
    object_id = "sha256:" + hashlib.sha256(payload).hexdigest()
    store = SemanticStreamStore(Path(":memory:"), clock=clock)
    store.put_object(schema_id="lawvm.test.record.v1", object_id=object_id, payload=payload)
    assert store.read_object(schema_id="lawvm.test.record.v1", object_id=object_id) == payload
    other = SemanticStreamStore(Path(":memory:"), clock=clock)
    with pytest.raises(SemanticStoreError):
        other.read_object(schema_id="lawvm.test.record.v1", object_id=object_id)
    store.close()
    other.close()


class _ScanCorpus:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.scans = 0

    def iter_source_bytes_for_internal_scan(
        self,
        *,
        min_year: int | None = None,
    ) -> tuple[tuple[str, bytes], ...]:
        del min_year
        self.scans += 1
        return ()


def test_commencement_index_misses_when_archive_fingerprint_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "finlex.farchive"
    path.write_bytes(b"v1")
    corpus = _ScanCorpus(path)
    monkeypatch.setattr("lawvm.finland.corpus.get_corpus", lambda: corpus)
    clear_separate_commencement_witness_cache()
    try:
        assert _separate_commencement_witness_index() == {}
        assert corpus.scans == 1
        assert _separate_commencement_witness_index() == {}
        assert corpus.scans == 1
        path.write_bytes(b"v1-changed")
        assert _separate_commencement_witness_index() == {}
        assert corpus.scans == 2
        assert _separate_commencement_witnesses_for_target("2018/947") == ()
        assert corpus.scans == 3
        assert _separate_commencement_witnesses_for_target("2018/947") == ()
        assert corpus.scans == 3
        path.write_bytes(b"v1-changed-again")
        assert _separate_commencement_witnesses_for_target("2018/947") == ()
        assert corpus.scans == 4
        clear_separate_commencement_witness_cache(corpus)
        assert _separate_commencement_witness_index.cache_info().currsize == 0
    finally:
        clear_separate_commencement_witness_cache()


def test_commencement_index_uses_object_identity_without_a_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _ScanCorpus(None)
    second = _ScanCorpus(None)
    current = {"corpus": first}
    monkeypatch.setattr("lawvm.finland.corpus.get_corpus", lambda: current["corpus"])
    clear_separate_commencement_witness_cache()
    try:
        assert _separate_commencement_witness_index() == {}
        assert _separate_commencement_witness_index() == {}
        assert first.scans == 1
        current["corpus"] = second
        assert _separate_commencement_witness_index() == {}
        assert second.scans == 1
        assert first.scans == 1
    finally:
        clear_separate_commencement_witness_cache()


def test_amendment_children_follow_the_fingerprint_keyed_map(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    maps = iter(({"parent": ["2010/1"]}, {"parent": ["2011/2"]}))
    monkeypatch.setattr(
        "lawvm.finland.amendment_index.get_amendment_children",
        lambda: next(maps),
    )
    assert amendment_children_by_parent() == {"parent": ["2010/1"]}
    assert amendment_children_by_parent() == {"parent": ["2011/2"]}


def test_amendment_child_edges_follow_the_fingerprint_keyed_map(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    maps = iter(
        (
            {"parent": [("2010/1", "oracle_amendedBy")]},
            {"parent": [("2011/2", "oracle_amendedBy")]},
        )
    )
    monkeypatch.setattr(
        "lawvm.finland.amendment_index.get_amendment_child_edges",
        lambda: next(maps),
    )
    from lawvm.finland.amendment_selection import amendment_child_edges_by_parent

    assert amendment_child_edges_by_parent() == {"parent": [("2010/1", "oracle_amendedBy")]}
    assert amendment_child_edges_by_parent() == {"parent": [("2011/2", "oracle_amendedBy")]}


class _Archive:
    def locators(self) -> list[str]:
        return []


class _SelectedArtifact:
    def __init__(self, locator: str) -> None:
        self.canonical_locator = locator
        self.version_tag = ""
        self.date_consolidated = None
        self.xml = None


class _LocatorCorpus:
    def __init__(self) -> None:
        self._archive = _Archive()

    def read_locator(self, locator: str) -> None:
        del locator
        return None


def test_bench_comparable_memos_include_pinned_as_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_select(
        archive: object,
        statute_id: str,
        selector: object = None,
        lang: str = "fin",
    ) -> tuple[object, SelectionProvenance]:
        del archive, statute_id, selector, lang
        calls.append("select")
        artifact = _SelectedArtifact(f"loc-{len(calls)}")
        return artifact, SelectionProvenance(selector_mode="bench_comparable")

    monkeypatch.setattr(
        "lawvm.finland.corpus.select_cached_consolidated_artifact_with_info",
        fake_select,
    )
    previous = pin_selection_as_of(dt.date(2020, 1, 1))
    # Cache-key isolation double: stands in for a CorpusStore where only
    # identity-keyed memo behaviour is under test.
    corpus = cast(CorpusStore, _LocatorCorpus())
    selector = ConsolidatedArtifactSelector.bench_comparable()
    try:
        _clear_selected_consolidated_locator_cache_for_tests()
        early = _consolidated_selector_cache_key(selector)
        assert early[-1] == "2020-01-01"
        latest = _consolidated_selector_cache_key(None)
        assert latest[-1] == ""
        first, _provenance = _selected_consolidated_locator_and_provenance_for_statute(
            "statute",
            corpus,
            selector,
        )
        again, _provenance = _selected_consolidated_locator_and_provenance_for_statute(
            "statute",
            corpus,
            selector,
        )
        assert first == again == "loc-1"
        assert len(calls) == 1
        pin_selection_as_of(dt.date(2024, 6, 1))
        assert _consolidated_selector_cache_key(selector)[-1] == "2024-06-01"
        second, _provenance = _selected_consolidated_locator_and_provenance_for_statute(
            "statute",
            corpus,
            selector,
        )
        assert second == "loc-2"
        assert len(calls) == 2
        keys = set(_SELECTED_CONSOLIDATED_LOCATOR_CACHE[corpus])
        assert {key[4] for key in keys} == {"2020-01-01", "2024-06-01"}
        assert all(isinstance(key[5], tuple) and len(key[5]) == 3 for key in keys)
        ctx = get_consolidated_oracle_context(
            "statute",
            corpus,
            selector,
        )
        assert ctx.locator == "loc-3"
        assert len(calls) == 3
    finally:
        pin_selection_as_of(previous)
        _clear_selected_consolidated_locator_cache_for_tests()


def test_latest_path_index_memo_keeps_an_empty_as_of_token() -> None:
    class _PathCorpus:
        def __init__(self) -> None:
            self.calls = 0

        def oracle_path_index(self) -> dict[str, str]:
            self.calls += 1
            return {"statute": "path"}

    # Cache-key isolation double: stands in for a CorpusStore where only
    # identity-keyed memo behaviour is under test.
    path_corpus = _PathCorpus()
    corpus = cast(CorpusStore, path_corpus)
    try:
        _clear_selected_consolidated_locator_cache_for_tests()
        first = _selected_consolidated_path_by_statute(corpus)
        second = _selected_consolidated_path_by_statute(corpus)
        assert first == second == {"statute": "path"}
        assert path_corpus.calls == 1
        stored = _SELECTED_CONSOLIDATED_PATH_INDEX_CACHE[corpus]
        assert {key[3] for key in stored} == {""}
        assert all(isinstance(key[4], tuple) and len(key[4]) == 3 for key in stored)
    finally:
        _clear_selected_consolidated_locator_cache_for_tests()


def test_johtolause_cache_keys_a_digest_not_the_xml_object() -> None:
    get_johtolause.cache_clear()
    try:
        xml = _xml(
            "<preamble><formula name='enactingClause'>"
            "muutetaan 3 § seuraavasti:"
            "</formula></preamble>"
        )
        copy = bytes(xml)
        assert get_johtolause(xml) == "muutetaan 3 § seuraavasti:"
        assert get_johtolause(copy) == "muutetaan 3 § seuraavasti:"
        info = get_johtolause.cache_info()
        assert info.hits == 1
        assert info.misses == 1
        assert info.maxsize == 512
        assert info.currsize == 1
        stored = list(get_johtolause._values)
        assert stored == [hashlib.blake2b(xml, digest_size=16).digest()]
        assert xml not in get_johtolause._values
        for index in range(512):
            get_johtolause(
                _xml(
                    "<preamble><formula name='enactingClause'>"
                    f"lisätään {index} § seuraavasti:"
                    "</formula></preamble>"
                )
            )
        assert get_johtolause.cache_info().currsize == 512
        assert hashlib.blake2b(xml, digest_size=16).digest() not in get_johtolause._values
    finally:
        get_johtolause.cache_clear()
