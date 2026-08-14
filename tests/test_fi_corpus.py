from __future__ import annotations
from typing_extensions import override

import datetime as dt
import fnmatch
from typing import Any, cast

import lxml.etree as etree

from lawvm import corpus_store as shared_corpus
from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland import corpus
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.corpus import _oracle_pending_amendment_suspect


class _FakeArchive:
    def __init__(self, mapping: dict[str, bytes]) -> None:
        self._mapping = mapping

    def get(self, path: str):
        return self._mapping.get(path)


class _FakeCorpus:
    def __init__(self, oracle_paths: dict[str, str], blobs: dict[str, bytes]) -> None:
        self._oracle_paths = oracle_paths
        self._archive: _FakeArchive | _LanguageArchive = _FakeArchive(blobs)
        self.selector_calls: list[object] = []

    def oracle_path_index(self, **kwargs: object):
        self.selector_calls.append(kwargs.get("selector"))
        return dict(self._oracle_paths)

    def read_locator(self, locator: str):
        return self._archive.get(locator)

    def read_oracle(self, sid: str):
        locator = self._oracle_paths.get(sid)
        if locator is None:
            return None
        return self._archive.get(locator)

    def read_source(self, statute_id: str):
        return self._archive.get(corpus.statute_url(statute_id))


class _ExpressionCorpus(_FakeCorpus):
    def read_oracle_expression(self, ref: Any, selector: Any = None) -> bytes:
        self.expression_language = ref.language.value
        return b"sv-oracle"


class _FakeArchiveStore:
    def __init__(self, locator_map: dict[str, list[str]], blobs: dict[str, bytes]) -> None:
        self._locator_map = locator_map
        self._blobs = blobs

    def get(self, url: str) -> bytes | None:
        return self._blobs.get(url)

    def locators(self, pattern: str = "%") -> list[str]:
        return list(self._locator_map.get(pattern, []))

    def fetch(self, url: str, max_age_hours: float | None = None) -> bytes | None:
        return self.get(url)

    def close(self) -> None:
        return None


class _LanguageArchive:
    """Minimal locator archive for language-isolated artifact selection."""

    def __init__(self, blobs: dict[str, bytes]) -> None:
        self._blobs = blobs

    def get(self, locator: str) -> bytes | None:
        return self._blobs.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        return sorted(
            locator
            for locator in self._blobs
            if fnmatch.fnmatch(locator, pattern.replace("%", "*"))
        )


def test_archive_source_adapter_keeps_direct_fallback_explicit() -> None:
    source = object()

    assert corpus._archive_from_source(source) is source
    assert corpus._archive_from_source(source, allow_direct_source=False) is None


def test_transparent_corpus_store_close_tolerates_archive_without_close() -> None:
    from lawvm.finland.transparent_store import TransparentCorpusStore

    store = TransparentCorpusStore(cast(Any, object()))

    store.close()


def test_transparent_corpus_store_closes_archive_through_typed_lifecycle_seam() -> None:
    from lawvm.finland.transparent_store import TransparentCorpusStore

    class _Closable:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    archive = _Closable()
    TransparentCorpusStore(cast(Any, archive)).close()

    assert archive.closed is True


def _consolidated_xml(*, version: str, date_consolidated: str) -> bytes:
    return f"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@{version}/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="{date_consolidated}" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
      <body><section><num>1 §</num><p>{version}</p></section></body>
    </akn>
    """.encode("utf-8")


def _source_xml(*, effective_date: str) -> bytes:
    return f"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRManifestation>
            <FRBRdate date="{effective_date}" name="dateIssued"/>
          </FRBRManifestation>
        </identification>
      </meta>
      <dateEntryIntoForce date="{effective_date}"/>
    </akn>
    """.encode("utf-8")


def test_cache_only_suspect_flags_base_oracle_with_pre_cutoff_amendment(monkeypatch) -> None:
    sid = "2020/508"
    oracle_path = "akn/fi/act/statute-consolidated/2020/508/fin@/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRExpression>
            <FRBRdate date="2022-05-20" name="dateConsolidated"/>
          </FRBRExpression>
        </identification>
      </meta>
    </akn>
    """
    amend_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta><proprietary><dateEntryIntoForce date="2021-07-01"/></proprietary></meta>
      <dateEntryIntoForce date="2021-07-01"/>
    </akn>
    """
    fake = _FakeCorpus(
        {sid: oracle_path},
        {
            oracle_path: oracle_xml,
            corpus.statute_url("2021/609"): amend_xml,
        },
    )
    monkeypatch.setattr(corpus, "_get_amendment_children_map", lambda: {sid: {"2021/609"}})

    suspect, pending = corpus.get_consolidated_oracle_suspect_cache_only(sid, cast(Any, fake))

    assert pending == ""
    assert suspect == "oracle_missing_version_pin despite amendment 2021/609 eff 2021-07-01 <= cutoff 2022-05-20"


def test_cache_only_suspect_records_unparseable_missing_pin_child(monkeypatch) -> None:
    sid = "2020/508"
    oracle_path = "akn/fi/act/statute-consolidated/2020/508/fin@/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRExpression>
            <FRBRdate date="2022-05-20" name="dateConsolidated"/>
          </FRBRExpression>
        </identification>
      </meta>
    </akn>
    """
    fake = _FakeCorpus(
        {sid: oracle_path},
        {
            oracle_path: oracle_xml,
            corpus.statute_url("2021/609"): b"<akn>",
        },
    )
    monkeypatch.setattr(corpus, "_get_amendment_children_map", lambda: {sid: {"2021/609"}})

    suspect, pending = corpus.get_consolidated_oracle_suspect_cache_only(sid, cast(Any, fake))

    assert suspect == ""
    assert pending == "oracle_missing_version_pin_amendment_unparseable:2021/609"


def test_cache_only_suspect_prefers_proven_child_over_unparseable_pending(monkeypatch) -> None:
    sid = "2020/508"
    oracle_path = "akn/fi/act/statute-consolidated/2020/508/fin@/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRExpression>
            <FRBRdate date="2022-05-20" name="dateConsolidated"/>
          </FRBRExpression>
        </identification>
      </meta>
    </akn>
    """
    amend_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta><proprietary><dateEntryIntoForce date="2021-07-01"/></proprietary></meta>
      <dateEntryIntoForce date="2021-07-01"/>
    </akn>
    """
    fake = _FakeCorpus(
        {sid: oracle_path},
        {
            oracle_path: oracle_xml,
            corpus.statute_url("2021/1"): b"<akn>",
            corpus.statute_url("2021/609"): amend_xml,
        },
    )
    monkeypatch.setattr(corpus, "_get_amendment_children_map", lambda: {sid: {"2021/1", "2021/609"}})

    suspect, pending = corpus.get_consolidated_oracle_suspect_cache_only(sid, cast(Any, fake))

    assert pending == ""
    assert suspect == "oracle_missing_version_pin despite amendment 2021/609 eff 2021-07-01 <= cutoff 2022-05-20"


def test_cache_only_suspect_flags_expired_temporary_version_mid(monkeypatch) -> None:
    sid = "2006/1096"
    oracle_path = "akn/fi/act/statute-consolidated/2006/1096/fin@20151425/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRExpression>
            <FRBRdate date="2025-11-28" name="dateConsolidated"/>
          </FRBRExpression>
        </identification>
      </meta>
    </akn>
    """
    amend_xml = """
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta><proprietary><dateEntryIntoForce date="2016-01-01"/></proprietary></meta>
      <dateEntryIntoForce date="2016-01-01"/>
      <body>
        <p>Tämä laki tulee voimaan 1 päivänä tammikuuta 2016 ja se on voimassa 31 päivään toukokuuta 2019.</p>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus(
        {sid: oracle_path},
        {
            oracle_path: oracle_xml,
            corpus.statute_url("2015/1425"): amend_xml,
        },
    )
    monkeypatch.setattr(corpus, "_get_amendment_children_map", lambda: {sid: {"2015/1425"}})

    suspect, pending = corpus.get_consolidated_oracle_suspect_cache_only(sid, cast(Any, fake))

    assert pending == ""
    assert suspect == "2015/1425 expires 2019-05-31 < cutoff 2025-11-28"


def test_live_suspect_flags_future_version_mid_even_for_small_gap(monkeypatch) -> None:
    sid = "2016/258"
    oracle_path = "akn/fi/act/statute-consolidated/2016/258/fin@20211199/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRExpression>
            <FRBRdate date="2021-12-17" name="dateConsolidated"/>
          </FRBRExpression>
        </identification>
      </meta>
    </akn>
    """
    amend_xml = """
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRManifestation>
            <FRBRdate date="2021-12-17" name="dateIssued"/>
          </FRBRManifestation>
        </identification>
      </meta>
      <body>
        <section>
          <num>8 §</num>
          <content>
            <p>T\u00e4m\u00e4 asetus tulee voimaan 1 p\u00e4iv\u00e4n\u00e4 toukokuuta 2016 ja on voimassa vuoden 2023 loppuun.</p>
          </content>
        </section>
        <hcontainer name="entryIntoForce">
          <content>
            <p>T\u00e4m\u00e4 asetus tulee voimaan 31 p\u00e4iv\u00e4n\u00e4 joulukuuta 2021.</p>
          </content>
        </hcontainer>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus(
        {sid: oracle_path},
        {
            oracle_path: oracle_xml,
            corpus.statute_url("2021/1199"): amend_xml,
        },
    )

    suspect = corpus.get_consolidated_oracle_suspect(sid, cast(Any, fake))

    assert suspect == "2021/1199 eff 2021-12-31 > cutoff 2021-12-17"


def test_expression_oracle_suspect_uses_explicit_operation_language_for_timing() -> None:
    """FI–SV comparison keeps FI commencement authority beside the SV oracle.

    The Swedish source for 2007/180 carries the translated ``träder i kraft``
    sentence, but the shared Finnish effective-date parser intentionally owns
    only the FI operation expression.  A paired caller must therefore pass the
    operation language explicitly; the default same-language probe remains
    conservative and does not invent a cross-language fallback.
    """

    sid = "2002/1000"
    oracle_path = "finlex://sd-cons/2002/1000/swe@20070180/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}">
      <meta><identification>
        <FRBRWork><FRBRthis value="/akn/fi/act/statute-consolidated/2002/1000/swe@20070180/!main"/></FRBRWork>
        <FRBRManifestation><FRBRdate date="2007-02-15" name="dateConsolidated"/></FRBRManifestation>
      </identification></meta>
    </akn>
    """.encode()
    fi_source = _source_xml(effective_date="2007-02-22")
    sv_source = f"""
    <akn xmlns="{_AKN_NS}">
      <meta><identification><FRBRManifestation>
        <FRBRdate date="2007-02-15" name="dateIssued"/>
      </FRBRManifestation></identification></meta>
      <body><p>Detta beslut träder i kraft den 22 februari 2007.</p></body>
    </akn>
    """.encode()

    class PairedLanguageCorpus(_FakeCorpus):
        def read_oracle_expression(self, _ref: Any, _selector: Any = None) -> bytes:
            return oracle_xml

        def read_source_expression(self, ref: Any) -> bytes | None:
            return sv_source if ref.language.value == "sv" else fi_source

    fake = PairedLanguageCorpus(
        {sid: oracle_path},
        {oracle_path: oracle_xml, corpus.statute_url("2007/180"): fi_source},
    )
    selector = ConsolidatedArtifactSelector.exact_embedded_version("20070180")

    assert corpus.get_consolidated_oracle_suspect(
        sid,
        cast(Any, fake),
        selector=selector,
        lang="sv",
    ) is None
    assert corpus.get_consolidated_oracle_suspect(
        sid,
        cast(Any, fake),
        selector=selector,
        lang="sv",
        effective_date_language="fi",
    ) == "2007/180 eff 2007-02-22 > cutoff 2007-02-15"
    # The benchmark selector owns the typed Finlex-ahead policy.  Its admitted
    # artifact must not be excluded a second time by the legacy free-text
    # timing heuristic, even when FI timing is supplied explicitly.
    assert corpus.get_consolidated_oracle_suspect(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.bench_comparable(),
        lang="sv",
        effective_date_language="fi",
    ) is None


def test_oracle_reflected_source_vts_children_detects_explicit_late_ref(monkeypatch) -> None:
    sid = "1986/506"
    oracle_path = "akn/fi/act/statute-consolidated/1986/506/fin@19941264/main.xml"
    oracle_xml = """
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/1986/506/fin@19941264/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="1994-12-16" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
      <preface>
        <block name="noteAuthorial">
          <p>Tämä asetus on jätetty voimaan 2 §:ää lukuun ottamatta. Ks. L <ref href="/akn/fi/act/statute/2024/1049">1049/2024</ref>.</p>
        </block>
      </preface>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})
    monkeypatch.setattr(
        corpus,
        "_get_amendment_child_edges_map",
        lambda: {
            sid: [
                ("1994/1264", "oracle_amendedBy"),
                ("2024/1049", "source_vts_explicit"),
            ]
        },
    )

    got = corpus.get_consolidated_oracle_reflected_source_vts_children(sid, cast(Any, fake))

    assert got == {"2024/1049"}


def test_oracle_reflected_source_vts_children_ignores_unindexed_or_non_vts_refs(monkeypatch) -> None:
    sid = "1986/506"
    oracle_path = "akn/fi/act/statute-consolidated/1986/506/fin@19941264/main.xml"
    oracle_xml = """
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/1986/506/fin@19941264/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="1994-12-16" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
      <preface>
        <block name="noteAuthorial">
          <p>Ks. L <ref href="/akn/fi/act/statute/2024/1049">1049/2024</ref>.</p>
        </block>
      </preface>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})
    monkeypatch.setattr(
        corpus,
        "_get_amendment_child_edges_map",
        lambda: {
            sid: [
                ("1994/1264", "oracle_amendedBy"),
                ("2024/1049", "oracle_amendedBy"),
            ]
        },
    )

    got = corpus.get_consolidated_oracle_reflected_source_vts_children(sid, cast(Any, fake))

    assert got == set()


def test_oracle_reflected_section_original_versions_excludes_future_repeal_overlay() -> None:
    sid = "1953/317"
    oracle_path = "akn/fi/act/statute-consolidated/1953/317/fin@20050786/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_7v20030537" finlex:originalVersion="@20030537">
          <num>7 §</num>
          <subsection><content><p>Substantive reflected text.</p></content></subsection>
        </section>
        <section eId="sec_20v20230704" finlex:originalVersion="@20230704">
          <num>20 §</num>
          <subsection><content><p>20 § on kumottu lailla 704/2023, joka tulee voimaan 1.1.2024.</p></content></subsection>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_reflected_section_original_versions(sid, cast(Any, fake))

    assert got == {"2003/537"}


def test_single_future_repeal_overlay_versions_count_sections_not_evidence_channels() -> None:
    sid = "1992/110"
    oracle_path = "akn/fi/act/statute-consolidated/1992/110/fin@20260377/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_15bv20260377" finlex:originalVersion="@20260377">
          <num>15 b §</num>
          <content><p>15 b § on kumottu L:lla 22.5.2026/377, joka tulee voimaan 1.1.2027. Aiempi sanamuoto kuuluu:</p></content>
        </section>
        <section eId="sec_15bv20110873" finlex:originalVersion="@20110873">
          <num>15 b §</num>
          <subsection><content><p>Current wording.</p></content></subsection>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_single_future_repeal_overlay_versions(sid, cast(Any, fake))

    assert got == {"2026/377"}


def test_single_future_repeal_overlay_versions_excludes_broad_overlay_families() -> None:
    sid = "2001/1047"
    oracle_path = "akn/fi/act/statute-consolidated/2001/1047/fin@20260011/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_3v20260011" finlex:originalVersion="@20260011">
          <num>3 §</num>
          <content><p>3 § on kumottu L:lla 16.1.2026/11, joka tulee voimaan 1.7.2027. Aiempi sanamuoto kuuluu:</p></content>
        </section>
        <section eId="sec_42av20260011" finlex:originalVersion="@20260011">
          <num>42 a §</num>
          <content><p>42 a § on kumottu L:lla 16.1.2026/11, joka tulee voimaan 1.7.2027. Aiempi sanamuoto kuuluu:</p></content>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_single_future_repeal_overlay_versions(sid, cast(Any, fake))

    assert got == set()


def test_oracle_absent_repeal_target_versions_records_missing_chapter_target() -> None:
    sid = "2015/1635"
    oracle_path = "akn/fi/act/statute-consolidated/2015/1635/fin@20230741/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <chapter eId="chp_1">
          <num>1 luku</num>
          <section eId="chp_1__sec_1"><num>1 §</num></section>
        </chapter>
        <chapter eId="chp_3v20230741">
          <num>3 luku</num>
          <p>3 luku on kumottu L:lla 14.4.2023/741.</p>
        </chapter>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})
    operations = (
        LegalOperation(
            op_id="repeal_chapter_3",
            sequence=0,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("chapter", "3"),)),
            source=OperationSource(statute_id="2023/741", effective="2026-01-01"),
        ),
    )

    got = corpus.get_consolidated_oracle_absent_repeal_target_versions(
        sid,
        operations,
        cast(Any, fake),
    )

    assert got == {"2023/741"}


def test_oracle_absent_repeal_target_versions_records_section_repeal_shell() -> None:
    sid = "1988/989"
    oracle_path = "akn/fi/act/statute-consolidated/1988/989/fin@20020688/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_6"><num>6 §</num></section>
        <section eId="sec_7v20020688">
          <num>7 §</num>
          <content><p>7 § on kumottu L:lla 9.8.2002/688.</p></content>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})
    operations = (
        LegalOperation(
            op_id="repeal_section_7",
            sequence=0,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "7"),)),
            source=OperationSource(statute_id="2002/688", effective="2002-10-01"),
        ),
    )

    got = corpus.get_consolidated_oracle_absent_repeal_target_versions(
        sid,
        operations,
        cast(Any, fake),
    )

    assert got == {"2002/688"}


def test_oracle_reflected_section_original_versions_excludes_shadow_when_current_section_exists() -> None:
    sid = "2012/960"
    oracle_path = "akn/fi/act/statute-consolidated/2012/960/fin@20251505/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_5">
          <num>5 §</num>
          <subsection><content><p>Current pre-effective text.</p></content></subsection>
        </section>
        <section eId="sec_5v20251505" finlex:originalVersion="@20251505">
          <num>5 §</num>
          <subsection><content><p>Future shadow text.</p></content></subsection>
        </section>
        <section eId="sec_9">
          <num>9 §</num>
          <subsection eId="sec_9__subsec_1v20251505" finlex:originalVersion="@20251505">
            <content><p>Subsection-level preview text.</p></content>
          </subsection>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_reflected_section_original_versions(sid, cast(Any, fake))

    assert got == set()


def test_oracle_reflected_section_original_versions_reads_versioned_subsections() -> None:
    sid = "1948/404"
    oracle_path = "akn/fi/act/statute-consolidated/1948/404/fin@20240118/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="chp_2__sec_6bv20220569">
          <num>6 b §</num>
          <subsection eId="chp_2__sec_6bv20220569__subsec_1v20220569">
            <content><p>Older surrounding text.</p></content>
          </subsection>
          <subsection eId="chp_2__sec_6bv20220569__subsec_3v20240118">
            <content><p>Delayed reflected subsection text.</p></content>
          </subsection>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_reflected_section_original_versions(sid, cast(Any, fake))

    assert "2024/118" in got


def test_oracle_reflected_section_versions_maps_live_reflection_per_section() -> None:
    sid = "2002/1126"
    oracle_path = "akn/fi/act/statute-consolidated/2002/1126/fin@20050886/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <chapter eId="chp_6">
          <num>6 luku</num>
          <section eId="chp_6__sec_2v20040466" finlex:originalVersion="@20040466">
            <num>2 §</num>
            <subsection><content><p>Live temporary fee list reflected to 2004/466.</p></content></subsection>
          </section>
          <section eId="chp_6__sec_14">
            <num>14 §</num>
            <subsection><content><p>Base registration fee text.</p></content></subsection>
          </section>
          <section eId="chp_6__sec_19v20050886">
            <num>19 §</num>
            <content><p>19 § on kumottu L:lla 11.11.2005/886.</p></content>
          </section>
        </chapter>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_reflected_section_versions(sid, cast(Any, fake))

    # §2 is reflected to its 2004/466 source; §14 (base, no version) is not mapped.
    assert got.get(("6", "2")) == {"2004/466"}
    assert ("6", "14") not in got
    # §19's kumottu shell still carries a versioned eId reflection.
    assert got.get(("6", "19")) == {"2005/886"}


def test_oracle_reflected_section_versions_excludes_historical_validity_notice() -> None:
    """A past-tense ``oli väliaikaisesti voimassa`` shell must not reflect a version."""
    sid = "1996/931"
    oracle_path = "akn/fi/act/statute-consolidated/1996/931/fin@20231191/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <chapter eId="chp_6">
          <num>6 luku</num>
          <section eId="chp_6__sec_43av20231191" finlex:originalVersion="@20231191">
            <num>43 a §</num>
            <subsection><content><p>Live reflected provision.</p></content></subsection>
          </section>
          <section eId="chp_6__sec_43bv20120991" finlex:originalVersion="@20120991">
            <num>43 b §</num>
            <content><p>43 b § oli väliaikaisesti voimassa 1.1.2013-31.12.2016 L:lla 991/2012.</p></content>
          </section>
        </chapter>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_reflected_section_versions(sid, cast(Any, fake))

    assert got.get(("6", "43a")) == {"2023/1191"}
    # The lapsed temporary shell must NOT pin 2012/991 alive.
    assert ("6", "43b") not in got


def test_oracle_reflected_section_original_versions_reads_child_repeal_notice() -> None:
    sid = "2020/389"
    oracle_path = "akn/fi/act/statute-consolidated/2020/389/fin@20220512/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_12">
          <num>12 §</num>
          <subsection eId="sec_12__subsec_8v20220512">
            <content><p>8 momentti on kumottu A:lla 28.6.2022/512.</p></content>
          </subsection>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    got = corpus.get_consolidated_oracle_reflected_section_original_versions(sid, cast(Any, fake))

    assert got == {"2022/512"}


def test_get_ground_truth_preserves_distinct_same_slot_versioned_subsections() -> None:
    """Full-text oracle extraction must preserve distinct same-eId-base siblings.

    This is the 2012/316 pattern: Finlex encodes an existing unnumbered
    subsection and a later inserted unnumbered fee subsection with the same
    positional eId base. They are distinct live provisions, not historical
    duplicates.
    """
    sid = "2012/316"
    oracle_path = "akn/fi/act/statute-consolidated/2012/316/fin@20240859/main.xml"
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
      <body>
        <section eId="sec_1v20150795" finlex:originalVersion="@20150795">
          <num>1 §</num>
          <subsection eId="sec_1v20150795__subsec_1v20150795">
            <intro><p>Chargeable decisions are:</p></intro>
            <paragraph eId="sec_1v20150795__subsec_1v20150795__para_1v20150795">
              <num>1)</num>
              <content><p>operating licence;</p></content>
            </paragraph>
          </subsection>
          <subsection eId="sec_1v20150795__subsec_1v20240859" finlex:originalVersion="@20240859">
            <content><p>The fee is 7 135 euros.</p></content>
          </subsection>
        </section>
      </body>
    </akn>
    """.encode("utf-8")
    fake = _FakeCorpus({sid: oracle_path}, {oracle_path: oracle_xml})

    text = corpus.get_ground_truth(sid, cast(Any, fake))

    assert "Chargeable decisions are" in text
    assert "The fee is 7 135 euros." in text


# ---------------------------------------------------------------------------
# _oracle_pending_amendment_suspect tests
# ---------------------------------------------------------------------------

_FINLEX_NS = "http://data.finlex.fi/schema/finlex"
_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"

_PENDING_ORACLE_XML = f"""
<akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
  <meta>
    <finlex:amendedBy>
      <finlex:statuteReference>
        <finlex:ref href="/akn/fi/act/statute/2024/917">917/2024</finlex:ref>
        <finlex:inForce>
          <finlex:dateEntryIntoForce date="2024-12-31">31.12.2024</finlex:dateEntryIntoForce>
        </finlex:inForce>
      </finlex:statuteReference>
    </finlex:amendedBy>
  </meta>
</akn>
""".encode("utf-8")

_WITHIN_CUTOFF_ORACLE_XML = f"""
<akn xmlns="{_AKN_NS}" xmlns:finlex="{_FINLEX_NS}">
  <meta>
    <finlex:amendedBy>
      <finlex:statuteReference>
        <finlex:ref href="/akn/fi/act/statute/2023/500">500/2023</finlex:ref>
        <finlex:inForce>
          <finlex:dateEntryIntoForce date="2024-06-01">1.6.2024</finlex:dateEntryIntoForce>
        </finlex:inForce>
      </finlex:statuteReference>
    </finlex:amendedBy>
  </meta>
</akn>
""".encode("utf-8")


def test_oracle_pending_amendment_suspect_detects_future_entry_in_force() -> None:
    """amendedBy entry with eff date >180 days after cutoff → returns pending suspect string."""
    oracle_tree = etree.fromstring(_PENDING_ORACLE_XML)
    # Gap must exceed 180-day grace period to trigger detection
    cutoff = dt.date(2024, 5, 1)

    result = _oracle_pending_amendment_suspect(oracle_tree, cutoff)

    assert result is not None
    assert "pending: 2024/917" in result
    assert "eff 2024-12-31" in result
    assert "cutoff 2024-05-01" in result


def test_oracle_pending_amendment_suspect_returns_none_when_in_force_within_cutoff() -> None:
    """amendedBy entry with eff date at or before cutoff → returns None."""
    oracle_tree = etree.fromstring(_WITHIN_CUTOFF_ORACLE_XML)
    cutoff = dt.date(2024, 12, 19)

    result = _oracle_pending_amendment_suspect(oracle_tree, cutoff)

    assert result is None


def test_oracle_pending_amendment_suspect_returns_none_for_oracle_with_no_amended_by() -> None:
    """Oracle with no amendedBy block → returns None."""
    oracle_xml = f"""
    <akn xmlns="{_AKN_NS}"><meta></meta></akn>
    """.encode("utf-8")
    oracle_tree = etree.fromstring(oracle_xml)
    cutoff = dt.date(2024, 12, 19)

    result = _oracle_pending_amendment_suspect(oracle_tree, cutoff)

    assert result is None


def test_archive_corpus_store_prefers_versioned_consolidated_locator() -> None:
    sid = "2002/738"
    versioned = shared_corpus.oracle_url(sid, version="20250001")
    unversioned = f"finlex://sd-cons/{sid}/fin/main.xml"

    archive = _FakeArchiveStore(
        {
            f"finlex://sd-cons/{sid}/fin@%/main.xml": [unversioned, versioned],
            "finlex://sd-cons/%/fin@%/main.xml": [unversioned, versioned],
        },
        {
            unversioned: b"unversioned",
            versioned: b"versioned",
        },
    )
    store = shared_corpus.ArchiveCorpusStore(archive)

    assert store.read_oracle(sid) == b"versioned"
    assert store.oracle_path_index() == {sid: versioned}


def test_archive_corpus_store_ignores_unversioned_consolidated_locator() -> None:
    sid = "2002/738"
    unversioned = f"finlex://sd-cons/{sid}/fin/main.xml"

    archive = _FakeArchiveStore(
        {
            f"finlex://sd-cons/{sid}/fin@%/main.xml": [unversioned],
            "finlex://sd-cons/%/fin@%/main.xml": [unversioned],
        },
        {
            unversioned: b"unversioned",
        },
    )
    store = shared_corpus.ArchiveCorpusStore(archive)

    assert store.read_oracle(sid) is None
    assert store.oracle_path_index() == {}


def test_ground_truth_bytes_uses_explicit_selector() -> None:
    sid = "2002/738"
    latest_locator = "finlex://sd-cons/2002/738/fin@20250001/main.xml"
    exact_locator = "finlex://sd-cons/2002/738/fin@20240012/main.xml"
    fake = _FakeCorpus(
        {
            sid: exact_locator,
        },
        {
            latest_locator: b"<akn><body><section><p>latest</p></section></body></akn>",
            exact_locator: b"<akn><body><section><p>exact</p></section></body></akn>",
        },
    )

    data = corpus.get_ground_truth_bytes(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.exact_embedded_version("20240012"),
    )

    assert data == b"<akn><body><section><p>exact</p></section></body></akn>"
    assert fake.selector_calls[-1] == ConsolidatedArtifactSelector.exact_embedded_version("20240012")


def test_ground_truth_bytes_latest_selector_uses_default_cached_path() -> None:
    sid = "2002/738"
    latest_locator = "finlex://sd-cons/2002/738/fin@20250001/main.xml"
    fake = _FakeCorpus(
        {sid: latest_locator},
        {
            latest_locator: b"<akn><body><section><p>latest</p></section></body></akn>",
        },
    )

    data = corpus.get_ground_truth_bytes(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.latest_cached_editorial(),
    )

    assert data == b"<akn><body><section><p>latest</p></section></body></akn>"
    assert fake.selector_calls[-1] is None


def test_ground_truth_bytes_bench_selector_uses_direct_selected_artifact() -> None:
    sid = "2014/1429"
    older = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    ahead = "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
    archive = _FakeArchiveStore(
        {"finlex://sd-cons/2014/1429/fin@%/main.xml": [ahead, older]},
        {
            ahead: _consolidated_xml(version="20250001", date_consolidated="2024-01-15"),
            older: _consolidated_xml(version="20240012", date_consolidated="2024-01-15"),
            corpus.statute_url("2025/1"): _source_xml(effective_date="2025-02-01"),
            corpus.statute_url("2024/12"): _source_xml(effective_date="2024-01-01"),
        },
    )

    class _DirectSelectorCorpus:
        def __init__(self) -> None:
            self._archive = archive

        def oracle_path_index(self, **kwargs: object):
            raise AssertionError("custom bench selector should not force global oracle index rebuild")

        def read_locator(self, locator: str):
            return archive.get(locator)

    data = corpus.get_ground_truth_bytes(
        sid,
        cast(Any, _DirectSelectorCorpus()),
        selector=ConsolidatedArtifactSelector.bench_comparable(),
    )

    # Commencement override (sibling commit "Fix FI bench oracle prior wording
    # projection"): 20250001 has effective 2025-02-01 — already commenced — so
    # it is accepted as a valid bench oracle UNCONDITIONALLY, regardless of the
    # ~383-day date_consolidated↔effective gap.  An in-force law is the better
    # oracle than the older 20240012; the 180-day gap tolerance applies only to
    # not-yet-commenced (future-dated) amendments.  bench_comparable therefore
    # selects the latest commenced version, 20250001.
    #
    # Oracle-grounded evidence for this being the correct selection: the
    # analogous real commenced amendment 2017/93 scores err 0.00% / lev 0.00%
    # under this selection, and aggregate FI bench is unchanged at
    # 97.93% / 99.69%.
    assert data is not None
    assert b"20250001" in data


def test_ground_truth_tree_uses_explicit_selector() -> None:
    sid = "2002/738"
    exact_locator = "finlex://sd-cons/2002/738/fin@20240012/main.xml"
    fake = _FakeCorpus(
        {sid: exact_locator},
        {
            exact_locator: b"""
            <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
              <body><section><num>1</num><p>exact</p></section></body>
            </akn>
            """,
        },
    )

    tree = corpus.get_ground_truth_tree(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.exact_embedded_version("20240012"),
    )

    assert tree is not None
    assert "exact" in "".join(cast(Any, tree).itertext())


def test_akn_path_to_url_rejects_unversioned_consolidated_locator() -> None:
    assert (
        shared_corpus.akn_path_to_url(
            "akn/fi/act/statute-consolidated/2014/1429/fin/main.xml",
        )
        is None
    )


def test_get_consolidated_oracle_context_uses_selected_locator_and_embedded_date() -> None:
    sid = "2014/1429"
    locator = "finlex://sd-cons/2014/1429/fin@20190112/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20190112/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="2024-12-19" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
    </akn>
    """
    fake = _FakeCorpus({sid: locator}, {locator: oracle_xml})

    ctx = corpus.get_consolidated_oracle_context(sid, cast(Any, fake))

    assert ctx.locator == locator
    assert ctx.cutoff_date == dt.date(2024, 12, 19)
    assert ctx.oracle_version_amendment_id == "2019/112"


def test_get_consolidated_oracle_context_honors_selector() -> None:
    sid = "2014/1429"
    selected_locator = "finlex://sd-cons/2014/1429/fin@20190112/main.xml"
    other_locator = "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20190112/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="2024-01-01" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
    </akn>
    """

    class _SelectorAwareCorpus(_FakeCorpus):
        @override
        def oracle_path_index(self, **kwargs: object):
            selector = kwargs.get("selector")
            if selector == ConsolidatedArtifactSelector.exact_embedded_version("20190112"):
                return {sid: selected_locator}
            return {sid: other_locator}

    fake = _SelectorAwareCorpus(
        {sid: other_locator},
        {
            selected_locator: oracle_xml,
            other_locator: oracle_xml,
        },
    )

    ctx = corpus.get_consolidated_oracle_context(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.exact_embedded_version("20190112"),
    )

    assert ctx.locator == selected_locator
    assert ctx.oracle_version_amendment_id == "2019/112"


def test_get_consolidated_oracle_inspection_includes_selector_mode() -> None:
    sid = "2014/1429"
    locator = "finlex://sd-cons/2014/1429/fin@20190112/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20190112/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="2024-12-19" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
    </akn>
    """
    fake = _FakeCorpus({sid: locator}, {locator: oracle_xml})

    inspection = corpus.get_consolidated_oracle_inspection(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.exact_embedded_version("20190112"),
    )

    assert inspection.locator == locator
    assert inspection.cutoff_date == dt.date(2024, 12, 19)
    assert inspection.oracle_version_amendment_id == "2019/112"
    assert inspection.selector_mode == "exact_embedded_version"


def test_sv_oracle_context_adapts_expression_tag_to_swe_archive_code() -> None:
    sid = "2015/147"
    locator = "finlex://sd-cons/2015/147/swe@20150147/main.xml"
    oracle_xml = b"""
    <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
      <meta>
        <identification source="">
          <FRBRWork>
            <FRBRthis value="/akn/fi/act/statute-consolidated/2015/147/swe@20150147/!main"/>
          </FRBRWork>
          <FRBRManifestation>
            <FRBRdate date="2015-02-12" name="dateConsolidated"/>
          </FRBRManifestation>
        </identification>
      </meta>
      <body><section><num>1</num><p>sv</p></section></body>
    </akn>
    """
    fake = _FakeCorpus({}, {})
    cast(Any, fake)._archive = _LanguageArchive({locator: oracle_xml})

    context = corpus.get_consolidated_oracle_context(
        sid,
        cast(Any, fake),
        selector=ConsolidatedArtifactSelector.latest_cached_editorial(),
        lang="sv",
    )

    assert context.language == "sv"
    assert context.locator == locator
    assert context.oracle_version_amendment_id == sid
    assert context.version_tag == "20150147"
    assert context.cutoff_date == dt.date(2015, 2, 12)
    assert context.manifestation_digest


def test_swe_oracle_fallback_adapts_archive_code_to_expression_tag() -> None:
    fake = _ExpressionCorpus({}, {})

    oracle = corpus._read_oracle_bytes_for_language(
        "2015/147",
        cast(Any, fake),
        pit_version="",
        selector=None,
        lang="swe",
    )

    assert oracle == b"sv-oracle"
    assert fake.expression_language == "sv"
