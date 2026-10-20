"""Tests for the Korea observed-source XML waist."""

import hashlib
from datetime import datetime
from typing import cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.korea.observed_state import (
    KoreanIdentityStatus,
    KoreanObservedNodeKind,
    observe_korean_archive_locator,
    parse_korean_law_xml,
)
from lawvm.korea.acquisition import KoreanArchive

_KOREA_FARCHIVE = resolve_farchive_path("korea.farchive", explicit_env="LAWVM_KOREA_FARCHIVE_DB")[0]


# A compact excerpt copied from an archived Legalize raw detail response
# (골재채취법시행령, 법령키 0022521998021915639).  It retains the provider's
# Korean tag names and source-key conventions; it is a source-language witness,
# not a hand-authored replay fixture.
CORPUS_WITNESS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="0022521998021915639">
  <기본정보>
    <법령ID>002252</법령ID><공포일자>19980219</공포일자><공포번호>15639</공포번호>
    <법종구분 법종구분코드="A0007">대통령령</법종구분>
    <법령명_한글>골재채취법시행령</법령명_한글><시행일자>19980219</시행일자>
    <제개정구분>타법개정</제개정구분>
  </기본정보>
  <조문>
    <조문단위 조문키="0001001"><조문번호>1</조문번호><조문제목>목적</조문제목>
      <조문내용>제1조(목적)</조문내용>
      <항><항번호>①</항번호><항내용>내용</항내용>
        <호><호번호>1.</호번호><호내용>항목</호내용>
          <목><목번호>가.</목번호><목내용>세부항목</목내용></목>
        </호>
      </항>
    </조문단위>
  </조문>
  <부칙><부칙단위 부칙키="1998021915639"><부칙공포번호>15639</부칙공포번호>
    <부칙내용>이 영은 공포한 날부터 시행한다.</부칙내용></부칙단위></부칙>
  <별표><별표단위 별표키="000100E"><별표번호>0001</별표번호><별표제목>등록기준</별표제목>
    <별표내용>표 내용</별표내용></별표단위></별표>
  <개정문><개정문내용>개정문 witness</개정문내용></개정문>
  <제개정이유><제개정이유내용>개정이유 witness</제개정이유내용></제개정이유>
</법령>
""".encode()


def test_corpus_witness_builds_observed_tree_without_replay_authority() -> None:
    state = parse_korean_law_xml(CORPUS_WITNESS_XML, source_locator="kr://fixture/10057.xml", mst="253527")

    assert state.identity is not None
    assert state.identity.title == "골재채취법시행령"
    assert state.identity.mst == "253527"
    assert state.identity.promulgation_number == "15639"
    assert state.articles[0].identity.key == "article:0001001"
    assert state.articles[0].children[0].identity.key == "article:0001001/paragraph:①"
    assert state.articles[0].children[0].children[0].children[0].kind is KoreanObservedNodeKind.SUBITEM
    assert state.supplementary[0].identity.key == "supplementary:1998021915639"
    assert state.annexes[0].identity.key == "annex:000100E"
    assert state.amendment_text == "개정문 witness"
    assert state.amendment_reason == "개정이유 witness"
    assert state.as_summary()["authority"] == "observed_source_witness_only"
    assert state.as_summary()["replay_operations"] == 0
    assert not state.blocking


def test_duplicate_source_units_are_retained_and_block_identity_promotion() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        '<조문단위 조문키="0001001">',
        '<조문단위 조문키="0001001"><조문번호>9</조문번호><조문내용>duplicate</조문내용></조문단위>'
        '<조문단위 조문키="0001001">',
    ).encode("utf-8")
    state = parse_korean_law_xml(raw, source_locator="kr://fixture/duplicate.xml")

    assert len(state.articles) == 2
    assert all(article.identity.status is KoreanIdentityStatus.AMBIGUOUS for article in state.articles)
    assert any(finding.code == "kr.observe.duplicate_article_source_key" for finding in state.findings)
    assert state.blocking


def test_structural_heading_units_leave_duplicate_article_key_lane() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        '<조문단위 조문키="0001001"><조문번호>1</조문번호><조문제목>목적</조문제목>',
        '<조문단위 조문키="0001001"><조문번호>1</조문번호><조문내용>제1장 총칙</조문내용></조문단위>'
        '<조문단위 조문키="0001001"><조문번호>1</조문번호><조문내용>제1절 목적</조문내용></조문단위>'
        '<조문단위 조문키="0001001"><조문번호>1</조문번호><조문제목>목적</조문제목>',
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/headings.xml")

    assert len(state.articles) == 1
    assert len(state.headings) == 2
    assert {node.identity.status for node in state.headings} == {KoreanIdentityStatus.RESOLVED}
    assert {marker.value for node in state.headings for marker in node.markers} >= {"장", "절"}
    assert any(finding.code == "kr.observe.article_heading_reclassified" for finding in state.findings)
    assert not any(finding.code == "kr.observe.duplicate_article_source_key" for finding in state.findings)
    assert not state.blocking


def test_heading_shape_with_article_title_stays_in_article_lane() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<조문제목>목적</조문제목>",
        "<조문제목>제목이 있는 조문</조문제목>",
    ).replace(
        "<조문내용>제1조(목적)</조문내용>",
        "<조문내용>제1장이라는 표현을 설명한다.</조문내용>",
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/heading-negative.xml")

    assert state.articles[0].kind is KoreanObservedNodeKind.ARTICLE
    assert not any(finding.code == "kr.observe.article_heading_reclassified" for finding in state.findings)


def test_unmodeled_nested_source_shape_is_a_typed_residual() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<항><항번호>①</항번호>",
        "<항><미래구조><미래내용>보존해야 함</미래내용></미래구조><항번호>①</항번호>",
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/unmodeled.xml")

    residuals = [finding for finding in state.findings if finding.code == "kr.observe.unmodeled_nested_tag"]
    assert len(residuals) == 1
    assert residuals[0].source_snippet == "보존해야 함"
    assert not residuals[0].blocking
    assert state.articles[0].children[0].identity.key == "article:0001001/paragraph:①"


def test_unmodeled_nested_metadata_and_annex_shapes_are_accounted_for() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<법령ID>002252</법령ID>",
        "<법령ID>002252</법령ID><추가메타><값>보존</값></추가메타>",
    ).replace(
        "<별표내용>표 내용</별표내용>",
        "<별표내용>표 내용</별표내용><별표확장><값>보존</값></별표확장>",
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/unmodeled-metadata.xml")

    residuals = [finding for finding in state.findings if finding.code == "kr.observe.unmodeled_nested_tag"]
    assert {finding.source_path.rsplit("/", 1)[-1].split("[", 1)[0] for finding in residuals} == {
        "추가메타",
        "별표확장",
    }
    assert not state.blocking


def test_long_duplicate_child_witness_is_truncated_not_crashing() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "</호>",
        f'</호><호><호번호>1.</호번호><호내용>{"x" * 800}</호내용></호>',
        1,
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/long-duplicate.xml")

    duplicate = [finding for finding in state.findings if finding.code == "kr.observe.ambiguous_child_identity"]
    assert duplicate
    assert len(duplicate[0].source_snippet) <= 400
    assert state.blocking


def test_duplicate_child_label_uses_explicit_body_ordinal_as_typed_recovery() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        '<호><호번호>1.</호번호><호내용>항목</호내용>',
        '<호><호번호>5.</호번호><호내용>5. 첫 번째 항목</호내용></호>'
        '<호><호번호>5.</호번호><호내용>5의2. 두 번째 항목</호내용>',
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/child-label-recovery.xml")

    items = state.articles[0].children[0].children
    assert [item.label for item in items] == ["5.", "5의2"]
    assert [item.identity.key for item in items] == [
        "article:0001001/paragraph:①/item:5",
        "article:0001001/paragraph:①/item:5의2",
    ]
    assert not any(finding.code == "kr.observe.ambiguous_child_identity" for finding in state.findings)
    recovery = [
        finding
        for finding in state.findings
        if finding.code == "kr.observe.child_label_recovered_from_text.v1"
    ]
    assert len(recovery) == 1
    assert recovery[0].source_snippet.startswith("5의2.")
    assert any(
        marker.tag == "child_label_recovered_from_text" and marker.value == "5->5의2"
        for marker in items[1].markers
    )
    assert not state.blocking


def test_unlabeled_paragraph_wrapper_preserves_article_context_for_items() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<항><항번호>①</항번호><항내용>내용</항내용>",
        "<항>",
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/implicit-paragraph.xml")

    paragraph = state.articles[0].children[0]
    item = paragraph.children[0]
    assert paragraph.label == ""
    assert paragraph.identity.status is KoreanIdentityStatus.UNRESOLVED
    assert item.identity.key == "article:0001001/item:1"
    assert any(marker.tag == "implicit_paragraph_container" for marker in paragraph.markers)
    assert any(finding.code == "kr.observe.implicit_paragraph_container.v1" for finding in state.findings)
    assert not state.blocking


def test_invalid_xml_carries_offending_snippet() -> None:
    state = parse_korean_law_xml("<법령><기본정보>".encode(), source_locator="kr://fixture/bad.xml")

    assert state.identity is None
    assert state.blocking
    assert state.findings[0].code == "kr.observe.xml_invalid"
    assert "<법령>" in state.findings[0].source_snippet


def test_missing_archive_locator_is_typed() -> None:
    class EmptyArchive:
        def get(self, locator: str, *, at: datetime | None = None) -> bytes | None:
            del locator, at
            return None

    state = observe_korean_archive_locator(cast(KoreanArchive, EmptyArchive()), "kr://missing")

    assert state.raw_sha256 == ""
    assert state.findings[0].code == "kr.observe.source_locator_missing"
    assert state.blocking


def test_manifest_hash_is_source_hash() -> None:
    state = parse_korean_law_xml(CORPUS_WITNESS_XML, source_locator="kr://fixture/hash.xml")

    assert state.raw_sha256 == hashlib.sha256(CORPUS_WITNESS_XML).hexdigest()


def test_editorial_revision_suffix_is_typed_marker_not_legal_text() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<조문내용>제1조(목적)</조문내용>",
        "<조문내용>제1조(목적) &lt;개정 2026.2.19&gt;</조문내용>",
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/editorial-marker.xml")

    article = state.articles[0]
    assert article.text == "제1조(목적)"
    assert [(marker.tag, marker.value) for marker in article.markers] == [
        ("editorial_revision", "<개정 2026.2.19>"),
    ]


def test_child_repeal_tombstone_is_typed_and_ordinary_deletion_prose_is_not() -> None:
    raw = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<호내용>항목</호내용>",
        "<호내용>1. 삭제 &lt;2026.2.19&gt;</호내용>",
    ).encode("utf-8")

    state = parse_korean_law_xml(raw, source_locator="kr://fixture/child-repeal-marker.xml")
    item = state.articles[0].children[0].children[0]

    assert any(marker.tag == "repeal_placeholder" for marker in item.markers)
    assert any(finding.code == "kr.observe.repeal_placeholder.v1" for finding in state.findings)

    ordinary = CORPUS_WITNESS_XML.decode("utf-8").replace(
        "<호내용>항목</호내용>",
        "<호내용>삭제 권한을 행사한다.</호내용>",
    ).encode("utf-8")
    ordinary_state = parse_korean_law_xml(
        ordinary,
        source_locator="kr://fixture/ordinary-deletion-prose.xml",
    )
    ordinary_item = ordinary_state.articles[0].children[0].children[0]
    assert not any(marker.tag == "repeal_placeholder" for marker in ordinary_item.markers)


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_archive_witness_parses_one_legalize_detail() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = observe_korean_archive_locator(archive, "kr://legalize/cache/detail/10057.xml")
    finally:
        archive.close()

    assert state.identity is not None
    assert state.identity.law_id == "002252"
    assert state.articles
    assert state.supplementary
    assert state.annexes


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_archive_heading_units_are_not_article_duplicates() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = observe_korean_archive_locator(archive, "kr://legalize/cache/detail/10087.xml")
    finally:
        archive.close()

    assert state.headings
    assert all(node.kind is KoreanObservedNodeKind.HEADING for node in state.headings)
    assert not any(finding.code == "kr.observe.duplicate_article_source_key" for finding in state.findings)
