"""Supplementary-root references stay in the explicit Japan address compartment."""

from typing import cast

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.commencement import assess_revision_commencement
from lawvm.japan.dossier import _clause_dict
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_exact_quote_clause, lower_japanese_clause
from lawvm.japan.models import JPRevisionRecord
from lawvm.japan.replay import replay_japanese_operation
from lawvm.japan.sources import open_japan_farchive, resolve_japan_farchive_path
from lawvm.japan.target_resolution import (
    resolve_japanese_quote_target,
    resolve_japanese_structural_target,
)


_JAPAN_ARCHIVE = resolve_japan_farchive_path()[0]

def _revision() -> JPRevisionRecord:
    return JPRevisionRecord.from_payload(
        {
            "law_revision_id": "401AC0000000001_20240101_506AC0000000003",
            "law_type": "Act",
            "law_title": "試験法",
            "amendment_law_id": "506AC0000000003",
            "amendment_law_num": "令和六年法律第一号",
            "amendment_law_title": "試験法の一部を改正する法律",
            "amendment_enforcement_date": "2024-01-01",
        },
        endpoint="test",
    )


def _statute(*, duplicate_supplement: bool = False) -> IRStatute:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="本文"),),
    )

    def supplement(label: str) -> IRNode:
        content = IRNode(kind=IRNodeKind.CONTENT, text="旧文言")
        article = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(content,),
        )
        return IRNode(
            kind=IRNodeKind.APPENDIX,
            label=label,
            children=(article,),
        )

    supplements = (supplement("1"), supplement("2")) if duplicate_supplement else (supplement("1"),)
    return IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=body,
        supplements=supplements,
    )


def test_supplementary_exact_quote_resolves_and_replays_in_supplements() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>附則第一条中「旧文言」を「新文言」に改める。</p></body></html>".encode(),
        locator="jp://test/supplement-quote.html",
        artifact_id="supplement-quote",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.target_path[0].root == "supplements"
    clause_projection = _clause_dict(clause)
    assert clause_projection is not None
    target_path = cast(list[dict[str, object]], clause_projection["target_path"])
    assert target_path[0]["root"] == "supplements"

    statute = _statute()
    resolution = resolve_japanese_quote_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert not resolution.residuals
    assert resolution.value.target_address is not None
    assert resolution.value.target_address.root == "supplements"

    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="506AC0000000003",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert replay.after.body.children[0].text == "本文"
    assert replay.after.supplements[0].children[0].children[0].text == "新文言"


def test_supplementary_root_continuation_covers_nested_quote_targets() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>附則第七条の五第一項中「六分の十五」を"
            "「四分の十」に改め、同項第一号中「百分の六十一」を"
            "「百分の六十四」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/supplement-root-continuation.html",
        artifact_id="supplement-root-continuation",
    )
    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = next(
        item for item in parsed.value.clauses if item.old_text.text == "百分の六十一"
    )
    assert [
        (reference.level, reference.label, reference.root)
        for reference in clause.target_path
    ] == [
        ("article", "7_5", "supplements"),
        ("paragraph", "1", "supplements"),
        ("item", "1", "supplements"),
    ]
    assert clause.target_path[1].normalization_rule_id == (
        "japan.amendment.supplementary_root_continuation.v1"
    )
    assert clause.target_path[2].normalization_rule_id == (
        "japan.amendment.supplementary_root_continuation.v1"
    )

    item = IRNode(kind=IRNodeKind.ITEM, label="1", text="百分の六十一")
    paragraph = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(item,))
    article = IRNode(kind=IRNodeKind.SECTION, label="7_5", children=(paragraph,))
    statute = IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(kind=IRNodeKind.APPENDIX, label="7_5", children=(article,)),
        ),
    )
    resolution = resolve_japanese_quote_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert resolution.value.target_address is not None
    assert resolution.value.target_address.root == "supplements"
    assert not any(
        item.kind == "japan_quote_target_conjunction_shape_unresolved"
        for item in resolution.residuals
    )


def test_parenthetical_supplementary_citation_does_not_inherit_root() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>附則第五条中（第六条第一項関係）"
            "「旧」を「新」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/supplement-root-parenthetical.html",
        artifact_id="supplement-root-parenthetical",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]

    assert [(reference.level, reference.root) for reference in clause.target_path] == [
        ("article", "supplements"),
        ("article", "unresolved"),
        ("paragraph", "unresolved"),
    ]


def test_supplementary_root_continuation_rejoins_article_sibling_after_nested_path() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>附則第七条第八項及び第十二条第六項中"
            "「旧」を「新」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/supplement-root-sibling.html",
        artifact_id="supplement-root-sibling",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]

    assert [reference.root for reference in clause.target_path] == [
        "supplements",
        "supplements",
        "supplements",
        "supplements",
    ]
    assert clause.target_path[2].normalization_rule_id == (
        "japan.amendment.supplementary_root_continuation.v1"
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_archived_supplementary_root_continuation_witness() -> None:
    locator = (
        "jp://source/house/act/201%3A%E4%BB%A4%E5%92%8C%E4%BA%8C%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E5%8D%81%E5%9B%9B%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp%2F"
        "internet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20120200331014.htm/text.html"
    )
    archive = open_japan_farchive(readonly=True)
    try:
        manifestation = parse_house_manifestation(
            archive.get(locator) or b"",
            locator=locator,
            artifact_id="archived-supplement-root-continuation",
        )
    finally:
        archive.close()
    parsed = parse_japanese_amendments(manifestation)
    clause = next(
        item
        for item in parsed.value.clauses
        if item.clause_id == "jpclause:c3024e8af7cea7241e3dc323"
    )
    assert [reference.root for reference in clause.target_path] == [
        "supplements",
        "supplements",
        "supplements",
    ]


def test_supplementary_structural_repeal_does_not_touch_body() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>附則第一条を削る。</p></body></html>".encode(),
        locator="jp://test/supplement-repeal.html",
        artifact_id="supplement-repeal",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    statute = _statute()
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert resolution.value.target_address is not None
    assert resolution.value.target_address.root == "supplements"
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="506AC0000000003",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert replay.after.body.children[0].text == "本文"
    assert replay.after.supplements[0].children == ()


def test_parenthetical_supplementary_root_remains_unresolved() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>附則（施行期日）第一条を削る。</p></body></html>".encode(),
        locator="jp://test/supplement-unresolved.html",
        artifact_id="supplement-unresolved",
    )
    parsed = parse_japanese_amendments(manifestation)
    clause = parsed.value.clauses[0]
    assert clause.target_path[0].root == "unresolved"
    resolution = resolve_japanese_structural_target(_statute(), clause)
    assert resolution.value.status == "not_found"
    assert any(
        item.kind == "japan_structural_root_unresolved"
        for item in resolution.residuals
    )


def test_duplicate_supplementary_articles_are_ambiguous() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>附則第一条を削る。</p></body></html>".encode(),
        locator="jp://test/supplement-ambiguous.html",
        artifact_id="supplement-ambiguous",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    resolution = resolve_japanese_structural_target(
        _statute(duplicate_supplement=True), clause
    )
    assert resolution.value.status == "ambiguous"
    assert resolution.value.target_address is None
    assert any(
        item.kind == "japan_structural_target_ambiguous"
        for item in resolution.residuals
    )
