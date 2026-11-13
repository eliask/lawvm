"""Synthetic and corpus-shaped witnesses for the Korea replay seam."""

import hashlib
import time
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.semantic_types import StructuralAction
from lawvm.korea.observed_state import parse_korean_law_xml
from lawvm.korea.replay import (
    KoreanArticleInsertionClaim,
    KoreanArticleInsertionGroupClaim,
    KoreanArticleRepealClaim,
    KoreanArticleReplacementClaim,
    KoreanArticleReplacementGroupClaim,
    KoreanGazetteWitness,
    KoreanQuotedDeletionClaim,
    KoreanQuotedInsertion,
    KoreanQuotedInsertionClaim,
    KoreanQuotedInsertionGroupClaim,
    KoreanQuotedReplacement,
    KoreanQuotedReplacementClaim,
    KoreanRevisionChainWitness,
    KoreanScopedInsertionClaim,
    KoreanScopedInsertionGroupClaim,
    KoreanScopedRepealClaim,
    KoreanScopedReplacementClaim,
    KoreanScopedReplacementGroupClaim,
    KoreanReplayStatus,
    KoreanStrictStatus,
    parse_korean_quoted_replacement,
    parse_korean_quoted_replacement_batch,
    replay_korean_claim_batch,
    replay_korean_quoted_replacement,
)

_KOREA_FARCHIVE = resolve_farchive_path("korea.farchive", explicit_env="LAWVM_KOREA_FARCHIVE_DB")[0]
_REPLAY_MODULE = Path(__file__).parents[1] / "src" / "lawvm" / "korea" / "replay.py"
_REPLAY_PARSER_MODULE = _REPLAY_MODULE.with_name("replay_parser.py")
_REPLAY_LOWERING_MODULE = _REPLAY_MODULE.with_name("replay_lowering.py")
_REPLAY_NORMALIZATION_MODULE = _REPLAY_MODULE.with_name("replay_normalization.py")


OLD_ITEM = (
    "3. 「자동차관리법」 제84조제2항제1호, 제2호부터 제13호까지, 제13호의2, "
    "제15호의2, 제18호 및 제19호와 같은 조 제3항제1호ㆍ제2호 및 제4호부터 "
    "제7호까지의 규정에 따른 과태료"
)
NEW_ITEM = (
    "3. 「자동차관리법」 제84조제3항제1호부터 제3호까지, 제7호ㆍ제9호ㆍ제10호, "
    "같은 조 제4항제1호ㆍ제2호ㆍ제3호, 제5호부터 제7호까지, 제10호ㆍ제12호ㆍ제13호ㆍ"
    "제13호의2ㆍ제15호의3ㆍ제15호의4ㆍ제15호의5ㆍ제18호의3ㆍ제19호 및 같은 조 "
    "제5항제2호ㆍ제2호의2ㆍ제6호의2의 규정에 따른 과태료"
)
AMENDMENT = (
    "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
    '제14조제1항제3호 중 "제5호,"를 "제7호ㆍ제9호ㆍ제10호,"로, '
    '"제15호의2ㆍ제18호ㆍ제18호의2"를 "제15호의3ㆍ제15호의4ㆍ제15호의5"로, '
    '"제5호ㆍ제6호ㆍ제6호의2"를 "제6호의2"로 한다. '
    "부칙 이 영은 공포한 날부터 시행한다."
)
REPLAY_OLD_ITEM = "3. 제5호, 제15호의2ㆍ제18호ㆍ제18호의2 제5호ㆍ제6호ㆍ제6호의2"
REPLAY_NEW_ITEM = "3. 제7호ㆍ제9호ㆍ제10호, 제15호의3ㆍ제15호의4ㆍ제15호의5 제6호의2"


def test_replay_orchestrator_stays_maintenance_sized() -> None:
    """Keep parser/transport growth out of the replay orchestration seam."""

    assert len(_REPLAY_MODULE.read_text(encoding="utf-8").splitlines()) < 4_000
    assert len(_REPLAY_PARSER_MODULE.read_text(encoding="utf-8").splitlines()) < 10_000
    assert len(_REPLAY_LOWERING_MODULE.read_text(encoding="utf-8").splitlines()) < 1_500
    assert len(_REPLAY_NORMALIZATION_MODULE.read_text(encoding="utf-8").splitlines()) < 1_500


def test_article_quote_boundary_prefilter_is_bounded_on_long_source() -> None:
    """The lexical routing predicate must not quadratic-scan amendment prefixes."""

    from lawvm.korea.replay_parser import _article_anchor_inside_quoted_span

    text = ('"citation 제52조" and ' * 1_600) + ' 제7조 '
    starts = tuple(range(0, len(text), 17))
    started = time.perf_counter()
    states = tuple(_article_anchor_inside_quoted_span(text, start) for start in starts)
    elapsed = time.perf_counter() - started

    assert any(states)
    # The old Python prefix walk took several seconds on this bounded source;
    # keep a generous CI margin while preventing a regression to that shape.
    assert elapsed < 2.0


def _xml(
    *,
    item_text: str,
    amendment_text: str,
    date: str,
    first_item_text: str = "첫 번째 항목",
    second_item_text: str = "두 번째 항목",
) -> bytes:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>질서위반행위규제법 시행령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문>
    <조문단위 조문키="0014001"><조문번호>14</조문번호><조문제목>과태료</조문제목>
      <조문내용>제14조(과태료)</조문내용>
      <항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>
        <호><호번호>1.</호번호><호내용>{first_item_text}</호내용></호>
        <호><호번호>2.</호번호><호내용>{second_item_text}</호내용></호>
        <호><호번호>3.</호번호><호내용>{item_text}</호내용></호>
      </항>
    </조문단위>
  </조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _multi_article_xml(*, article_texts: tuple[str, ...], amendment_text: str, date: str) -> bytes:
    articles = "".join(
        f'''<조문단위 조문키="000{index}{date}"><조문번호>{index}</조문번호>
      <조문내용>{text}</조문내용></조문단위>'''
        for index, text in enumerate(article_texts, start=1)
    )
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문>{articles}</조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _flat_article_xml(*, article_text: str, amendment_text: str, date: str) -> bytes:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>질서위반행위규제법 시행령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>{article_text}</조문내용></조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _article_items_xml(
    *,
    article_text: str,
    item_texts: tuple[str, ...],
    amendment_text: str,
    date: str,
    article_number: str = "14",
    article_variant: str = "",
) -> bytes:
    items = "".join(
        f"<호><호번호>{index}.</호번호><호내용>{index}. {text}</호내용></호>"
        for index, text in enumerate(item_texts, start=1)
    )
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>{article_number}</조문번호>
    <조문가지번호>{article_variant}</조문가지번호>
    <조문내용>{article_text}</조문내용>{items}
  </조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _structured_article_xml(
    *,
    article_text: str,
    paragraphs: tuple[str, ...],
    amendment_text: str,
    date: str,
) -> bytes:
    paragraph_xml = "".join(
        f"<항><항번호>{chr(ord('①') + index)}</항번호><항내용>{text}</항내용></항>"
        for index, text in enumerate(paragraphs)
    )
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>질서위반행위규제법 시행령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>{article_text}</조문내용>{paragraph_xml}</조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _renumber_article_xml(
    *,
    paragraphs: tuple[str, ...],
    amendment_text: str,
    date: str,
) -> bytes:
    paragraph_xml = "".join(
        f"<항><항번호>{chr(ord('①') + index)}</항번호><항내용>{text}</항내용></항>"
        for index, text in enumerate(paragraphs)
    )
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>연번이동 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="00107528"><조문번호>28</조문번호>
    <조문내용>제28조(시험)</조문내용>{paragraph_xml}</조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _structured_scoped_xml(
    *,
    paragraph_text: str,
    item_texts: tuple[str, ...],
    amendment_text: str,
    date: str,
) -> bytes:
    """Build one paragraph carrying explicitly numbered item descendants."""

    items = "".join(
        f"<호><호번호>{index}.</호번호><호내용>{index}. {text}</호내용></호>"
        for index, text in enumerate(item_texts, start=1)
    )
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>제14조(시험)</조문내용>
    <항><항번호>①</항번호><항내용>① {paragraph_text}</항내용>{items}</항>
  </조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def _mixed_target_group_xml(
    *,
    item_texts: tuple[str, str, str],
    amendment_text: str,
    date: str,
) -> bytes:
    labels = (("1", "5"), ("2", "7"), ("3", "10"))
    paragraphs = "".join(
        f'''<항><항번호>{paragraph}.</항번호><항내용>{paragraph}. 본문</항내용>
          <호><호번호>{item}.</호번호><호내용>{item}. {text}</호내용></호>
        </항>'''
        for (paragraph, item), text in zip(labels, item_texts, strict=True)
    )
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보>
    <법령ID>010775</법령ID><공포일자>{date}</공포일자><공포번호>36452</공포번호>
    <법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>혼합대상 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="00140090"><조문번호>90</조문번호>
    <조문내용>제90조(시험)</조문내용>{paragraphs}
  </조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>
'''.encode()


def test_grouped_quoted_replacement_parser_is_typed_and_complete() -> None:
    parsed = parse_korean_quoted_replacement(AMENDMENT)

    assert parsed.claim is not None
    assert isinstance(parsed.claim, KoreanQuotedReplacementClaim)
    assert parsed.claim.target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
        ("item", "3"),
    )
    assert len(parsed.claim.replacements) == 3
    assert parsed.claim.replacements[0].old_text == "제5호,"
    assert parsed.claim.replacements[-1].new_text == "제6호의2"
    assert parsed.claim.source_span[0] > 0
    assert not parsed.findings


    variant = parse_korean_quoted_replacement(
        '법령 일부를 다음과 같이 개정한다. 제13조의5제1항 중 "옛말"을 "새말"로 한다. 부칙'
    )
    assert variant.claim is not None
    assert variant.claim.target.article_label == "13의5"
    assert variant.claim.target.paragraph == "1"

    alternate_anchor = parse_korean_quoted_replacement(
        '법령 중 다음과 같이 한다. 제4조제1항중 "옛말"을 "새말"로 한다.'
    )
    assert alternate_anchor.claim is not None

    nested_quotes = parse_korean_quoted_replacement(
        '법령 일부를 다음과 같이 개정한다. '
        '제4조 중 "의료법(이하 "법"이라 한다)"을 "의료법(이하 "의료법"이라 한다)"으로 한다.'
    )
    assert nested_quotes.claim is not None
    assert isinstance(nested_quotes.claim, KoreanQuotedReplacementClaim)
    assert nested_quotes.claim.replacements[0].old_text == '의료법(이하 "법"이라 한다)'
    assert nested_quotes.claim.replacements[0].new_text == '의료법(이하 "의료법"이라 한다)'


def test_adjacent_quoted_replacement_sequence_is_typed_and_replayed() -> None:
    """Some older notices omit the comma between same-target replacements."""

    amendment = (
        "인접구문 시험법령 일부를 다음과 같이 개정한다. "
        '제14조제1항 중 "alpha"를 "gamma"로 "beta"를 "delta"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="alpha beta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/adjacent-sequence-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="gamma delta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/adjacent-sequence-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.rule_id == "kr.replay.quoted_replacement.adjacent_sequence.v1"
    assert [(item.old_text, item.new_text) for item in claim.replacements] == [
        ("alpha", "gamma"),
        ("beta", "delta"),
    ]
    assert any(
        finding.code == "kr.replay.quoted_replacement.adjacent_sequence.v1"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2


def test_adjacent_quoted_replacement_sequence_does_not_widen_target_groups() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "인접구문 시험법령 일부를 다음과 같이 개정한다. "
        '제14조 및 제15조 중 "alpha"를 "gamma"로 "beta"를 "delta"로 한다. 부칙'
    )

    assert not any(
        isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.rule_id == "kr.replay.quoted_replacement.adjacent_sequence.v1"
        for claim in parsed.claims
    )
    assert any(
        finding.code == "kr.replay.target_group.distribution_marker_missing"
        or finding.code == "kr.replay.quoted_replacement.clause_unparsed"
        for finding in parsed.findings
    )


def test_mixed_explicit_and_dongjo_target_group_is_typed_and_replayed() -> None:
    amendment = (
        "혼합대상 시험법령 일부를 다음과 같이 개정한다. "
        '제90조제1항제5호ㆍ동조제2항제7호 및 동조제3항제10호중 '
        '"이 법"을 각각 "이 법 또는 어장관리법"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _mixed_target_group_xml(
            item_texts=("이 법", "이 법", "이 법"),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/mixed-target-group-pre.xml",
    )
    post = parse_korean_law_xml(
        _mixed_target_group_xml(
            item_texts=("이 법 또는 어장관리법", "이 법 또는 어장관리법", "이 법 또는 어장관리법"),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/mixed-target-group-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.rule_id == "kr.replay.quoted_replacement.target_set.context_inferred.v1"
    assert [target.address().path for target in claim.targets] == [
        (("section", "90"), ("paragraph", "1"), ("item", "5")),
        (("section", "90"), ("paragraph", "2"), ("item", "7")),
        (("section", "90"), ("paragraph", "3"), ("item", "10")),
    ]
    assert not parsed.blocking
    assert any(
        finding.code == "kr.replay.quoted_replacement.context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.strict_status is KoreanStrictStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.gazette_witness_missing" and finding.blocking
        for finding in account.findings
    )
    assert len(account.applied_operations) == 3
    composed = replay_korean_claim_batch(pre, post, parsed.claims)
    assert composed.replay_status is KoreanReplayStatus.EXACT

    orphan = parse_korean_quoted_replacement_batch(
        "혼합대상 시험법령 일부를 다음과 같이 개정한다. "
        '동조제2항제7호 및 동조제3항제10호중 "이 법"을 각각 '
        '"새 법"으로 한다. 부칙'
    )
    assert not any(
        isinstance(candidate, KoreanQuotedReplacementClaim)
        and "context_inferred" in candidate.rule_id
        for candidate in orphan.claims
    )
    assert orphan.blocking


def test_quoted_replacement_renumber_continuation_is_typed_and_replayed() -> None:
    amendment = (
        "연번이동 시험법령 일부를 다음과 같이 개정한다. "
        '제28조제3항중 "제1항 및 제2항"을 "제1항 내지 제3항"으로, '
        '"허가"를 "신고"로 하여 이를 제4항으로 하고, '
        "동조에 제3항을 다음과 같이 신설한다. ③새 문장. 부칙"
    )
    pre = parse_korean_law_xml(
        _renumber_article_xml(
            paragraphs=("첫 문장", "둘째 문장", "제1항 및 제2항 허가"),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/renumber-pre.xml",
    )
    post = parse_korean_law_xml(
        _renumber_article_xml(
            paragraphs=(
                "첫 문장",
                "둘째 문장",
                "③새 문장.",
                "제1항 내지 제3항 신고",
            ),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/renumber-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
    )

    assert claim.rule_id == "kr.replay.quoted_replacement.renumber.v1"
    renumber = claim.continuation_renumber
    assert renumber is not None
    assert renumber.destination.paragraph == "4"
    assert any(
        finding.code == "kr.replay.quoted_replacement.renumber_typed.v1"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert [operation.action for operation in account.applied_operations] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.TEXT_PATCH,
        StructuralAction.RENUMBER,
    ]
    assert len(account.migration_events) == 1
    assert str(account.migration_events[0].from_address) == "section:28/paragraph:3"
    assert str(account.migration_events[0].to_address) == "section:28/paragraph:4"

    composed = replay_korean_claim_batch(pre, post, parsed.claims)
    assert composed.replay_status is KoreanReplayStatus.EXACT
    assert len(composed.migration_events) == 1


def test_quoted_replacement_renumber_requires_the_typed_ireul_form() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "연번이동 시험법령 일부를 다음과 같이 개정한다. "
        '제28조제3항중 "옛"을 "새"로 하여 제4항으로 하고, 부칙'
    )

    assert not any(
        isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.continuation_renumber is not None
        for claim in parsed.claims
    )
    assert any(
        finding.code == "kr.replay.quoted_replacement.clause_unparsed"
        and finding.blocking
        for finding in parsed.findings
    )


def test_article_scoped_quoted_replacement_lowers_to_unique_descendant() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조 중 "alpha"를 "gamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3. alpha",
            first_item_text="first item",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/article-descendant-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. gamma",
            first_item_text="first item",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/article-descendant-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert [operation.target.path for operation in account.applied_operations] == [
        (("section", "14"), ("paragraph", "1"), ("item", "3"))
    ]
    assert any(
        finding.code == "kr.replay.text_target.descendant_unique.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT


def test_article_scoped_quoted_replacement_keeps_ambiguous_descendants_blocked() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조 중 "alpha"를 "gamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3. alpha",
            first_item_text="alpha",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/article-descendant-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. gamma",
            first_item_text="gamma",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/article-descendant-ambiguous-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )
    assert not any(
        finding.code == "kr.replay.text_target.descendant_unique.v1"
        for finding in account.findings
    )


def test_quoted_replacement_resolves_standalone_prefix_before_longer_word() -> None:
    """A quoted term may be a prefix of a distinct longer legal word."""

    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항 중 "특허청"을 "특허심판원"으로, '
        '"특허청장"을 "특허심판원장"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조(시험)",
            paragraphs=("특허청에 제출하고 특허청장을 수신인으로 한다.",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/bounded-prefix-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조(시험)",
            paragraphs=("특허심판원에 제출하고 특허심판원장을 수신인으로 한다.",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/bounded-prefix-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1

    account = replay_korean_quoted_replacement(pre, post, parsed.claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert not any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )
    assert any(
        finding.code == "kr.replay.quoted_replacement.surface_boundary.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_flat_article_replacement_can_explicitly_remove_prior_descendants() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) 새 본문. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. old child", amendment_text="", date="20190101"),
        source_locator="kr://fixture/flat-article-structured-pre.xml",
    )
    post = parse_korean_law_xml(
        _flat_article_xml(
            article_text="제14조(새 제목) 새 본문.",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/flat-article-structured-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanArticleReplacementClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_replacement.flat_replaces_structured.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert any(
        finding.code == "kr.replay.article_replacement.heading_space_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_flat_article_replacement_heading_parenthesis_is_not_a_subitem_marker() -> None:
    """A heading word before ``)`` must not trigger nested-child rejection."""

    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (등록 등) 새 본문. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. old child", amendment_text="", date="20190101"),
        source_locator="kr://fixture/flat-article-parenthesized-heading-pre.xml",
    )
    post = parse_korean_law_xml(
        _flat_article_xml(
            article_text="제14조 (등록 등) 새 본문.",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/flat-article-parenthesized-heading-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_replacement.flat_replaces_structured.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert not any(
        finding.code == "kr.replay.article_replacement.structured_children_unowned"
        and finding.blocking
        for finding in account.findings
    )


def test_article_replacement_boundary_does_not_swallow_mixed_repeal_clause() -> None:
    """Full typed target scanning bounds a body before an unsupported sibling op."""

    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) 새 본문. "
        "제15조 및 제16조제2항을 각각 삭제한다. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    article_claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleReplacementClaim)
    )

    assert article_claim.replacement_text == "제14조 (새 제목) 새 본문."
    assert "제15조 및 제16조제2항" not in article_claim.replacement_text
    assert any(finding.blocking for finding in parsed.findings)


def test_article_replacement_boundary_preserves_article_renumbering_residual() -> None:
    """A renumbering clause bounds the body without granting migration replay."""

    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) 새 본문. "
        "제15조를 제15조의2로 하고, 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    article_claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleReplacementClaim)
    )

    assert article_claim.replacement_text == "제14조 (새 제목) 새 본문."
    assert "제15조를 제15조의2" not in article_claim.replacement_text
    assert any(finding.blocking for finding in parsed.findings)


def test_flat_article_replacement_with_child_markers_remains_blocked() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) 1. 새 항목. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. old child", amendment_text="", date="20190101"),
        source_locator="kr://fixture/flat-article-marker-pre.xml",
    )
    post = parse_korean_law_xml(
        _flat_article_xml(
            article_text="제14조 (새 제목) 1. 새 항목",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/flat-article-marker-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanArticleReplacementClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.article_replacement.structured_children_unowned"
        and finding.blocking
        for finding in account.findings
    )


def test_structured_article_replacement_parses_typed_paragraph_payload() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) ①새 첫 문장. ②새 둘째 문장. 부칙"
    )
    pre = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조(옛 제목)",
            paragraphs=("①옛 첫 문장.", "②옛 둘째 문장."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/structured-article-replacement-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조(새 제목)",
            paragraphs=("①새 첫 문장.", "②새 둘째 문장."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/structured-article-replacement-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanArticleReplacementClaim)

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_replacement.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT


def test_structured_article_item_payload_does_not_misread_sentence_final_jas() -> None:
    """A prose-final ``자.`` is not a nested Korean ``목`` marker."""

    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. "
        "제14조 (시험) ① 문단이다. 1. 첫 자. 2. 둘째 항목. 부칙"
    )
    pre = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="옛 문단이다.",
            item_texts=("옛 첫 항목.", "옛 둘째 항목."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/article-item-final-ja-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="문단이다.",
            item_texts=("첫 자.", "둘째 항목."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/article-item-final-ja-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleReplacementClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.article_replacement.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_structured_article_replacement_normalizes_typed_middle_dot_transport() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) "
        "①첫 문장 관리·보급. ②둘째 문장 외과학·신경정신과학. 부칙"
    )
    pre = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조 (옛 제목)",
            paragraphs=("①옛 첫 문장.", "②옛 둘째 문장."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/structured-article-dot-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조 (새 제목)",
            paragraphs=("①첫 문장 관리ㆍ보급.", "②둘째 문장 외과학ㆍ신경정신과학."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/structured-article-dot-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.article_replacement.structured_dot_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT


def test_structured_article_replacement_without_observed_children_stays_blocked() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 한다. 제14조 (새 제목) ①새 첫 문장. ②새 둘째 문장. 부칙"
    )
    pre = parse_korean_law_xml(
        _flat_article_xml(
            article_text="제14조 (옛 제목)",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/structured-article-flat-pre.xml",
    )
    post = parse_korean_law_xml(
        _flat_article_xml(
            article_text="제14조 (새 제목) ①새 첫 문장. ②새 둘째 문장.",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/structured-article-flat-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.article_replacement.structured_children_unowned"
        and finding.blocking
        for finding in account.findings
    )


def test_same_target_quoted_deletion_continuation_is_typed_and_replayed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha"를 "gamma"로 하고, "beta"를 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3. alphaㆍbetaㆍomega",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/continuation-deletion-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. gammaㆍomega",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/continuation-deletion-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.rule_id == "kr.replay.quoted_replacement.continuation_deletion.v1"
    assert claim.continuation_deletions == ("beta",)
    assert any(
        finding.code == "kr.replay.quoted_replacement.continuation_deletion.v1"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert any(
        finding.code
        == "kr.replay.quoted_replacement.continuation_deletion.list_separator_cleanup.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT
    assert len(composed.applied_operations) == 2
    assert any(
        finding.code
        == "kr.replay.quoted_replacement.continuation_deletion.list_separator_cleanup.v1"
        and not finding.blocking
        for finding in composed.findings
    )


def test_same_target_quoted_replacement_does_not_absorb_target_continuation() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha"를 "gamma"로 하고, '
        '제14조제1항제2호 중 "beta"를 "delta"로 한다. 부칙'
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 2
    assert all(
        isinstance(claim, KoreanQuotedReplacementClaim)
        and not claim.continuation_deletions
        for claim in parsed.claims
    )
    assert not any(
        finding.code == "kr.replay.quoted_replacement.continuation_deletion.v1"
        for finding in parsed.findings
    )


def test_continuation_deletion_separator_cleanup_does_not_touch_plain_text() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha"를 "gamma"로 하고, "beta"를 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha beta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/plain-continuation-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gamma", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/plain-continuation-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.DIVERGENT
    assert not any(
        finding.code
        == "kr.replay.quoted_replacement.continuation_deletion.list_separator_cleanup.v1"
        for finding in account.findings
    )


def test_quoted_replacement_middle_dot_transport_variant_is_typed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·beta"를 "gamma·delta"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍbeta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/dot-variant-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gammaㆍdelta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/dot-variant-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.dot_variant.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.quoted_replacement.dot_variant.v1"
        and not finding.blocking
        for finding in composed.findings
    )


def test_quoted_replacement_new_dot_payload_keeps_canonical_spelling() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛말"을 "새·말"로 한다. 부칙'
    )
    canonical_item = "3. 앞 새·말 뒤"
    pre = parse_korean_law_xml(
        _xml(item_text="3. 앞 옛말 뒤", amendment_text="", date="20190101"),
        source_locator="kr://fixture/dot-payload-pre.xml",
    )
    later_snapshot = parse_korean_law_xml(
        _xml(item_text="3. 앞 새ㆍ말 뒤", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/dot-payload-post.xml",
    )
    canonical_post = parse_korean_law_xml(
        _xml(item_text=canonical_item, amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/dot-payload-canonical.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.replacements == (KoreanQuotedReplacement(old_text="옛말", new_text="새·말"),)

    landed = replay_korean_quoted_replacement(pre, canonical_post, claim)
    assert landed.replay_status is KoreanReplayStatus.EXACT
    assert landed.target_exact
    copied = replay_korean_quoted_replacement(pre, later_snapshot, claim)
    assert copied.replay_status is KoreanReplayStatus.DIVERGENT
    assert not copied.target_exact
    assert copied.replayed_root_sha256 == landed.replayed_root_sha256
    assert copied.replayed_target_sha256 == landed.replayed_target_sha256
    assert copied.replayed_root_sha256 != copied.post_root_sha256
    assert not any(
        finding.code == "kr.replay.quoted_replacement.dot_payload_transport.v1"
        for finding in copied.findings
    )

    composed = replay_korean_claim_batch(pre, later_snapshot, (claim,))
    canonical_batch = replay_korean_claim_batch(pre, canonical_post, (claim,))
    assert canonical_batch.replay_status is KoreanReplayStatus.EXACT
    assert composed.replay_status is KoreanReplayStatus.DIVERGENT
    assert composed.replayed_root_sha256 == canonical_batch.replayed_root_sha256
    assert composed.replayed_root_sha256 != composed.post_root_sha256
    assert not any(
        finding.code == "kr.replay.quoted_replacement.dot_payload_transport.v1"
        for finding in composed.findings
    )


def test_quoted_replacement_new_dot_payload_keeps_ambiguous_post_witness_unresolved() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛말"을 "새·말"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. 앞 옛말 뒤", amendment_text="", date="20190101"),
        source_locator="kr://fixture/dot-payload-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. 앞 새ㆍ말 및 새ㆍ말 뒤", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/dot-payload-ambiguous-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.DIVERGENT
    assert not any(
        finding.code == "kr.replay.quoted_replacement.dot_payload_transport.v1"
        for finding in account.findings
    )


def test_quoted_replacement_middle_dot_variant_keeps_ambiguous_cardinality_blocked() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·beta"를 "gamma·delta"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍbeta alphaㆍbeta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/dot-variant-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gammaㆍdelta alphaㆍbeta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/dot-variant-ambiguous-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )
    assert not any(
        finding.code == "kr.replay.quoted_replacement.dot_variant.v1"
        for finding in account.findings
    )


def test_quoted_deletion_middle_dot_transport_variant_is_typed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·beta"를 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍbeta, tail", amendment_text="", date="20190101"),
        source_locator="kr://fixture/deletion-dot-variant-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. , tail", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/deletion-dot-variant-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedDeletionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.dot_variant.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert replay_korean_claim_batch(pre, post, (claim,)).replay_status is KoreanReplayStatus.EXACT


def test_quoted_deletion_list_separator_transport_handles_comma_and_space_source() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·beta·"를 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha, betaㆍgamma", amendment_text="", date="20190101"),
        source_locator="kr://fixture/deletion-list-transport-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gamma", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/deletion-list-transport-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedDeletionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.quoted_replacement.list_separator_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert replay_korean_claim_batch(pre, post, (claim,)).replay_status is KoreanReplayStatus.EXACT


def test_quoted_deletion_list_separator_transport_rejects_ambiguous_lists() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·beta·"를 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha, betaㆍgamma alpha, betaㆍdelta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/deletion-list-transport-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gamma alpha, betaㆍdelta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/deletion-list-transport-ambiguous-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedDeletionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )


def test_quoted_replacement_comma_before_conjunction_transport_is_typed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha, 및 beta"를 "gamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha 및 beta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/comma-conjunction-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gamma", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/comma-conjunction-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.comma_conjunction_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_quoted_replacement_comma_before_conjunction_keeps_ambiguity_blocked() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha, 및 beta"를 "gamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3. alpha 및 beta alpha 및 beta",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/comma-conjunction-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. gamma alpha 및 beta",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/comma-conjunction-ambiguous-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )
    assert not any(
        finding.code == "kr.replay.quoted_replacement.comma_conjunction_transport.v1"
        for finding in account.findings
    )


def test_quoted_replacement_whitespace_transport_is_typed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alphabeta"를 "gamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha beta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/replacement-whitespace-transport-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gamma", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/replacement-whitespace-transport-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.quoted_replacement.whitespace_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert replay_korean_claim_batch(pre, post, (claim,)).replay_status is KoreanReplayStatus.EXACT


def test_whitespace_transport_preserves_internal_source_slot_in_extended_replacement() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alphabeta"를 "alphabetagamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha beta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/replacement-whitespace-slot-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. alpha betagamma", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/replacement-whitespace-slot-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.whitespace_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_quoted_replacement_whitespace_transport_rejects_ambiguous_matches() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alphabeta"를 "gamma"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alpha beta alpha beta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/replacement-whitespace-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. gamma alpha beta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/replacement-whitespace-ambiguous-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )


def test_quoted_replacement_form_prefix_transport_is_typed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "별지 제24호의2서식"을 "별지 제25호서식"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3. 제24호의2서식에 의한 접수증",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/form-prefix-transport-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. 제25호서식에 의한 접수증",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/form-prefix-transport-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.form_prefix_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.quoted_replacement.form_prefix_transport.v1"
        and not finding.blocking
        for finding in composed.findings
    )


def test_quoted_replacement_form_prefix_transport_rejects_ambiguous_matches() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "별지 제24호의2서식"을 "별지 제25호서식"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3. 제24호의2서식과 제24호의2서식",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/form-prefix-transport-ambiguous-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. 제25호서식과 제24호의2서식",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/form-prefix-transport-ambiguous-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.old_text_cardinality" and finding.blocking
        for finding in account.findings
    )
    assert not any(
        finding.code == "kr.replay.quoted_replacement.form_prefix_transport.v1"
        for finding in account.findings
    )


def test_quoted_insertion_middle_dot_transport_variant_preserves_anchor_form() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·" 다음에 "beta"를 삽입한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍ", amendment_text="", date="20190101"),
        source_locator="kr://fixture/insertion-dot-variant-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍbeta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/insertion-dot-variant-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.dot_variant.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert replay_korean_claim_batch(pre, post, (claim,)).replay_status is KoreanReplayStatus.EXACT


def test_quoted_insertion_payload_adopts_neighboring_list_separator() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "각종연구직렬과" 다음에 "교정·보도"를 삽입한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. 각종연구직렬과 전기ㆍ농업토목", amendment_text="", date="20190101"),
        source_locator="kr://fixture/insertion-payload-dot-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3. 각종연구직렬과 교정ㆍ보도ㆍ전기ㆍ농업토목",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insertion-payload-dot-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_insertion.list_separator_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_quoted_insertion_trailing_middle_dot_keeps_following_list_separator() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "alpha·" 다음에 "gamma"를 삽입한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍbeta", amendment_text="", date="20190101"),
        source_locator="kr://fixture/insertion-trailing-dot-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. alphaㆍgammaㆍbeta", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/insertion-trailing-dot-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.quoted_insertion.trailing_separator.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT
    assert any(
        finding.code == "kr.replay.quoted_insertion.trailing_separator.v1"
        and not finding.blocking
        for finding in composed.findings
    )


def test_quoted_insertion_whitespace_transport_is_typed_and_replays() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제14조제1항중 "승진후보자명부중에서" 다음에 "제외할 문구를"을 삽입하고 부칙'
    )
    pre = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="승진후보자명부 중에서 고순위자순으로 임용한다.",
            item_texts=("첫째 항목이다.",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/insertion-whitespace-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="승진후보자명부 중에서 제외할 문구를 고순위자순으로 임용한다.",
            item_texts=("첫째 항목이다.",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insertion-whitespace-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanQuotedInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_insertion.whitespace_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_heading_replacement_is_confined_to_typed_title_facet() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제1조의 제목 중 "과태료"를 "수수료"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(과태료) 과태료 본문",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/heading-facet-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(수수료) 과태료 본문",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/heading-facet-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.heading_replacement.facet.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_heading_replacement_accepts_bounded_whitespace_transport() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제1조의 제목 중 "의료감시기록부"를 "의료지도기록부"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(의료감시 기록부의 비치) 본문",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/heading-facet-whitespace-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(의료지도기록부의 비치) 본문",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/heading-facet-whitespace-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.heading_replacement.facet_whitespace_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_heading_replacement_accounts_owned_facet_when_body_also_changes() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제1조의 제목 중 "과태료"를 "수수료"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(과태료) 옛 본문",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/heading-facet-body-change-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(수수료) 새 본문",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/heading-facet-body-change-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.heading_replacement.facet_target_exact.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_heading_replacement_accounts_bounded_editorial_marker() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제1조의 제목 중 "과태료"를 "수수료"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(과태료) 옛 본문",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/heading-facet-editorial-marker-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(수수료&lt;개정 1994.9.27&gt;) 새 본문",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/heading-facet-editorial-marker-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.observe.editorial_revision_inline_heading.v1"
        and not finding.blocking
        for finding in post.findings
    )


def test_heading_replacement_does_not_fall_back_to_body_occurrence() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제1조의 제목 중 "과태료"를 "수수료"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(목적) 과태료 본문",),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/heading-facet-negative-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조(목적) 수수료 본문",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/heading-facet-negative-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.heading_replacement.facet_cardinality"
        and finding.blocking
        for finding in account.findings
    )


def test_shorthand_quoted_replacement_uses_only_typed_article_context() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛3"을 "새3"로, '
        '동조제1항제2호 중 "두 번째"를 "새 번째"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3.옛3",
            first_item_text="첫 번째 항목",
            second_item_text="두 번째 항목",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/quoted-shorthand-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3.새3",
            second_item_text="새 번째 항목",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/quoted-shorthand-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 2
    shorthand = parsed.claims[1]
    assert isinstance(shorthand, KoreanQuotedReplacementClaim)
    assert shorthand.rule_id == "kr.replay.quoted_replacement.shorthand.v1"
    assert shorthand.target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
        ("item", "2"),
    )
    assert any(
        finding.code == "kr.replay.quoted_replacement.context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )

    first = replay_korean_quoted_replacement(pre, post, parsed.claims[0])
    second = replay_korean_quoted_replacement(pre, post, shorthand)
    assert first.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert second.replay_status is KoreanReplayStatus.TARGET_EXACT

    composed = replay_korean_claim_batch(pre, post, parsed.claims)
    assert composed.replay_status is KoreanReplayStatus.EXACT
    assert len(composed.applied_operations) == 2
    assert not composed.findings


def test_shorthand_context_skips_cited_article_before_operative_antecedent() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제40조제1항중 "법 제52조의 규정에 의하여"를 "법 제52조제2항에 의하여"로 하고, '
        '동조제2항중 "옛 문장"을 "새 문장"으로 한다. 부칙'
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    shorthand = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.rule_id == "kr.replay.quoted_replacement.shorthand.v1"
    )

    assert len(shorthand) == 1
    assert shorthand[0].target.address().path == (
        ("section", "40"),
        ("paragraph", "2"),
    )
    assert any(
        finding.code == "kr.replay.quoted_replacement.context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )


def test_same_child_shorthand_uses_explicit_item_antecedent() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제14조제1항제2호중 "옛"을 "새"로 하고, '
        '동호중 "추가"를 "변경"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3.세 번째 항목",
            second_item_text="옛 추가",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/same-child-shorthand-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3.세 번째 항목",
            second_item_text="새 변경",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/same-child-shorthand-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 2
    shorthand = parsed.claims[1]
    assert isinstance(shorthand, KoreanQuotedReplacementClaim)
    assert shorthand.rule_id == "kr.replay.quoted_replacement.shorthand.v1"
    assert shorthand.target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
        ("item", "2"),
    )
    assert [(replacement.old_text, replacement.new_text) for replacement in shorthand.replacements] == [
        ("추가", "변경")
    ]
    assert not any(
        finding.code == "kr.replay.quoted_replacement.same_child_shorthand_unparsed"
        for finding in parsed.findings
    )

    account = replay_korean_claim_batch(pre, post, parsed.claims)
    assert account.replay_status is KoreanReplayStatus.EXACT
    assert len(account.applied_operations) == 2


def test_same_child_shorthand_without_antecedent_stays_residual() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        '법령 일부를 개정한다. 동호중 "옛"을 "새"로 한다. 부칙'
    )

    assert not parsed.claims
    finding = next(
        finding
        for finding in parsed.findings
        if finding.code == "kr.replay.quoted_replacement.same_child_shorthand_unparsed"
    )
    assert finding.blocking
    assert "동호중" in finding.source_snippet


def test_same_child_shorthand_accepts_article_component_after_middle_marker() -> None:
    """A non-migrating ``제11조중 제2항 ... 동항중`` keeps its target."""

    amendment = (
        "공무원임용시험령 일부를 다음과 같이 개정한다. "
        '제11조중 제2항을 "옛 문장"으로 하고, '
        '동항중 "특별승진시험"을 삭제하며, 부칙'
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanQuotedDeletionClaim)
    )
    assert len(claims) == 1
    assert claims[0].target.address().path == (
        ("section", "11"),
        ("paragraph", "2"),
    )
    assert claims[0].deleted_text == "특별승진시험"
    assert not any(
        finding.code == "kr.replay.quoted_replacement.same_child_shorthand_unparsed"
        for finding in parsed.findings
    )


def test_same_child_shorthand_after_renumber_stays_a_migration_residual() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "공무원임용시험령 일부를 다음과 같이 개정한다. "
        '제11조중 제2항을 제3항으로하며, 동항중 "특별승진시험"을 삭제하며, 부칙'
    )

    assert not any(
        isinstance(claim, KoreanQuotedDeletionClaim) and claim.target.article == "11"
        for claim in parsed.claims
    )
    finding = next(
        finding
        for finding in parsed.findings
        if finding.code == "kr.replay.quoted_replacement.same_child_shorthand_unparsed"
    )
    assert finding.blocking
    assert "제11조중 제2항" in finding.source_snippet


def test_shorthand_context_ignores_quoted_article_value_after_operative_header() -> None:
    amendment = (
        "의료법시행규칙 일부를 다음과 같이 개정한다. "
        '제7조제2항중 "제1조"를 "제4조"로 하고, '
        '동조제5항중 "및 제3항"을 삭제하며, '
        '동조에 제6항을 다음과 같이 신설한다. ⑥ 새 항이다. 부칙'
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    shorthand = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedDeletionClaim)
    )
    assert len(shorthand) == 1
    assert shorthand[0].target.address().path == (
        ("section", "7"),
        ("paragraph", "5"),
    )
    insertion = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionClaim)
    )
    assert len(insertion) == 1
    assert insertion[0].target.address().path == (
        ("section", "7"),
        ("paragraph", "6"),
    )


def test_shorthand_quoted_replacement_group_distributes_to_each_child() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛3"을 "새3"로, '
        '동조제1항제1호 및 제2호 중 "항목"을 각각 "새 항목"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(
            item_text="3.옛3",
            second_item_text="두 번째 항목",
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/quoted-shorthand-group-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3.새3",
            first_item_text="첫 번째 새 항목",
            second_item_text="두 번째 새 항목",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/quoted-shorthand-group-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    group = parsed.claims[1]
    assert isinstance(group, KoreanQuotedReplacementClaim)
    assert group.target_set is not None
    assert group.rule_id == "kr.replay.quoted_replacement.target_set.v1"
    assert [target.item for target in group.targets] == ["1", "2"]

    account = replay_korean_quoted_replacement(pre, post, group)

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2


def test_each_occurrence_quoted_replacement_is_typed_and_replayed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛말"을 각각 "새말"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3.옛말 앞 옛말 뒤", amendment_text="", date="20190101"),
        source_locator="kr://fixture/quoted-each-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3.새말 앞 새말 뒤", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/quoted-each-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.replace_all_occurrences

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.operations[0].text_patch is not None
    assert account.operations[0].text_patch.selector.occurrence == -1


def test_quoted_text_deletion_is_typed_and_replayed_as_delete_patch() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛말"을 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3.앞옛말뒤", amendment_text="", date="20190101"),
        source_locator="kr://fixture/quoted-deletion-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3.앞뒤", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/quoted-deletion-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedDeletionClaim)
    assert claim.deleted_text == "옛말"
    assert any(
        finding.code == "kr.replay.quoted_deletion.typed" and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 1
    operation = account.applied_operations[0]
    assert operation.action is StructuralAction.TEXT_PATCH
    assert operation.text_patch is not None
    assert operation.text_patch.kind.value == "delete"


def test_quoted_text_deletion_requires_a_quoted_old_span() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        "제14조제1항제3호를 삭제한다. 부칙"
    )

    assert not any(isinstance(claim, KoreanQuotedDeletionClaim) for claim in parsed.claims)


def test_quoted_text_insertion_is_typed_and_replayed_at_anchor() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛말" 다음에 "새말"을 삽입한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3.앞옛말뒤", amendment_text="", date="20190101"),
        source_locator="kr://fixture/quoted-insertion-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3.앞옛말새말뒤", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/quoted-insertion-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedInsertionClaim)
    assert claim.anchor_text == "옛말"
    assert claim.insertion_text == "새말"
    assert claim.placement == "after"
    assert any(
        finding.code == "kr.replay.quoted_insertion.typed" and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 1
    operation = account.applied_operations[0]
    assert operation.action is StructuralAction.TEXT_PATCH
    assert operation.text_patch is not None
    assert operation.text_patch.replacement == "옛말새말"


def test_quoted_text_insertion_requires_a_typed_position() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛말" "새말"을 삽입한다. 부칙'
    )

    assert not any(isinstance(claim, KoreanQuotedInsertionClaim) for claim in parsed.claims)


def test_coordinated_quoted_insertions_are_typed_and_replayed_in_order() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛가" 다음에 "새가"를 "옛다" 다음에 "새다"를 각각 삽입한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3.옛가 가운데 옛다", amendment_text="", date="20190101"),
        source_locator="kr://fixture/quoted-insertion-group-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3.옛가새가 가운데 옛다새다", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/quoted-insertion-group-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedInsertionGroupClaim)
    assert claim.insertions == (
        KoreanQuotedInsertion(anchor_text="옛가", insertion_text="새가", placement="after"),
        KoreanQuotedInsertion(anchor_text="옛다", insertion_text="새다", placement="after"),
    )
    assert any(
        finding.code == "kr.replay.quoted_insertion.group_typed" and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2


def test_mixed_quoted_insertion_and_replacement_continuation_is_typed() -> None:
    amendment = (
        "질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. "
        '제14조제1항제3호 중 "옛가" 다음에 "새가"를 "옛다" 다음에 "새다"를 '
        '각각 삽입하고 "옛말"을 "새·말"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3.옛가 가운데 옛다 옛말ㆍ끝", amendment_text="", date="20190101"),
        source_locator="kr://fixture/quoted-insertion-mixed-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(
            item_text="3.옛가새가 가운데 옛다새다 새ㆍ말ㆍ끝",
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/quoted-insertion-mixed-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedInsertionGroupClaim)
    assert claim.rule_id == "kr.replay.quoted_insertion.mixed.v1"
    assert claim.continuation_replacements == (
        KoreanQuotedReplacement(old_text="옛말", new_text="새·말"),
    )
    assert any(
        finding.code == "kr.replay.quoted_insertion.group_typed" and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 3
    assert any(
        finding.code
        == "kr.replay.quoted_replacement.mixed_continuation.dot_payload_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT


def test_unsupported_second_operative_clause_is_a_typed_residual() -> None:
    parsed = parse_korean_quoted_replacement(
        AMENDMENT.replace(" 부칙", " 제15조도 개정한다. 부칙")
    )

    assert parsed.claim is None
    assert parsed.findings[0].code == "kr.replay.quoted_replacement.trailing_operative_text"
    assert parsed.blocking


def test_batch_parser_keeps_multiple_supported_clauses_and_residuals() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조 중 "옛말"을 "새말"로 하고, '
        '제2조제1항 중 "가"를 "나"로 한다. 부칙'
    )

    assert [claim.target.address().path for claim in parsed.claims] == [
        (("section", "1"),),
        (("section", "2"), ("paragraph", "1")),
    ]
    assert not parsed.findings

    partial = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조 각 호 외의 부분 중 "옛말"을 "새말"로 한다.'
    )
    assert not partial.claims
    assert partial.blocking
    assert partial.findings[0].code == "kr.replay.quoted_replacement.target_cardinality"

    omission_tail = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조 중 "옛말"을 "새말"로 한다. ⑤부터 <28>까지 생략 제14조 생략'
    )
    assert len(omission_tail.claims) == 1
    assert [finding.code for finding in omission_tail.findings] == [
        "kr.replay.batch.editorial_omission_tail"
    ]
    assert not omission_tail.blocking

    mixed_tail = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조 중 "옛말"을 "새말"로 한다. 제2조도 개정한다.'
    )
    assert mixed_tail.blocking
    assert mixed_tail.findings[0].code == "kr.replay.batch.trailing_operative_residual"

    omitted_body = parse_korean_quoted_replacement_batch(
        "법령 본문과 동일하여 제개정문을 생략합니다."
    )
    assert not omitted_body.claims
    assert omitted_body.findings[0].code == "kr.replay.amendment_text.editorial_full_omission"
    assert not omitted_body.blocking


def test_batch_parser_owns_explicit_target_set_and_distribution_marker() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조제1항, 제2조제2항 및 제3조 중 "옛말"을 각각 "새말"로 한다. 부칙'
    )

    assert not parsed.findings
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.target_set is not None
    assert [target.address().path for target in claim.targets] == [
        (("section", "1"), ("paragraph", "1")),
        (("section", "2"), ("paragraph", "2")),
        (("section", "3"),),
    ]
    assert claim.rule_id == "kr.replay.quoted_replacement.target_set.v1"

    missing_marker = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조, 제2조 중 "옛말"을 "새말"로 한다.'
    )
    assert len(missing_marker.claims) == 1
    missing_marker_claim = missing_marker.claims[0]
    assert isinstance(missing_marker_claim, KoreanQuotedReplacementClaim)
    assert missing_marker_claim.target_set is not None
    assert missing_marker_claim.target_set.distribution.value == "single_replacement"
    assert missing_marker.findings[0].code == (
        "kr.replay.target_group.single_replacement_distribution"
    )
    assert not missing_marker.blocking

    multiple_replacements_without_marker = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조, 제2조 중 "옛말"을 "새말"로, "낡은말"을 "새말2"로 한다.'
    )
    assert not multiple_replacements_without_marker.claims
    assert multiple_replacements_without_marker.findings[0].code == (
        "kr.replay.target_group.distribution_marker_missing"
    )

    duplicate = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조, 제1조 중 "옛말"을 각각 "새말"로 한다.'
    )
    assert not duplicate.claims
    assert duplicate.blocking


def test_article_heading_replacement_is_typed_and_replays_exactly() -> None:
    amendment = (
        '다중조문 시험법령 일부를 다음과 같이 개정한다. '
        '제1조의 제목중 "옛제목"을 "새제목"으로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 (옛제목)", "제2조 (그대로)"), amendment_text="", date="20190101"),
        source_locator="kr://fixture/heading-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 (새제목)", "제2조 (그대로)"), amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/heading-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.rule_id == "kr.replay.heading_replacement.v1"
    assert claim.target.address().path == (("section", "1"),)
    assert claim.replacements[0].old_text == "옛제목"

    single = parse_korean_quoted_replacement(amendment)
    assert single.claim is not None
    assert single.claim.rule_id == "kr.replay.heading_replacement.v1"

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert "section:1" in account.changed_paths


def test_article_heading_scanner_does_not_authorize_paragraph_title_text() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        '법령 일부를 다음과 같이 개정한다. '
        '제1조제1항의 제목중 "옛제목"을 "새제목"으로 한다.'
    )

    assert not any(claim.rule_id == "kr.replay.heading_replacement.v1" for claim in parsed.claims)


def test_flat_whole_article_replacement_is_typed_and_replays_exactly() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제1조를 다음과 같이 한다. 제1조 (새 제목) 새 본문이다. "
        '제2조 중 "옛말"을 "새말"로 한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 (옛 제목) 옛 본문이다.", "옛말"), amendment_text="", date="20190101"),
        source_locator="kr://fixture/article-replace-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 (새 제목) 새 본문이다.", "새말"), amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/article-replace-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    article_claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleReplacementClaim)
    )
    assert len(article_claims) == 1
    assert article_claims[0].target.article_label == "1"
    assert article_claims[0].replacement_text == "제1조 (새 제목) 새 본문이다."

    account = replay_korean_quoted_replacement(pre, post, article_claims[0])

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 1
    assert account.applied_operations[0].action.value == "replace"
    assert account.applied_operations[0].payload is not None


def test_structured_whole_article_body_remains_a_typed_residual() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제1조를 다음과 같이 한다. 제1조 (새 제목) ① 첫째 문장이다. 1. 중첩 항목. 가. 중첩 목. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert not any(isinstance(claim, KoreanArticleReplacementClaim) for claim in parsed.claims)
    assert any(
        finding.code == "kr.replay.article_replacement.structured_body_unparsed"
        and finding.blocking
        for finding in parsed.findings
    )


def test_bare_whole_article_repeal_is_typed_and_replays_to_effective_absence() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조를 삭제한다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로", "제2조 본문"), amendment_text="", date="20190101"),
        source_locator="kr://fixture/repeal-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 삭제"),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/repeal-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanArticleRepealClaim)
    assert claim.target.article_label == "2"
    assert any(
        marker.tag == "repeal_placeholder"
        for article in post.articles
        if article.label == "2"
        for marker in article.markers
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.REPEAL
    assert account.post_target_sha256 == ""
    assert "section:2" in account.changed_paths


def test_coordinated_bare_article_repeal_is_typed_and_replays_each_target() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조 및 제3조를 각각 삭제한다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 본문", "제3조 본문"),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/repeal-group-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 삭제", "제3조 삭제"),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/repeal-group-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanArticleRepealClaim)
    assert claim.rule_id == "kr.replay.article_repeal.group.v1"
    assert tuple(target.article_label for target in claim.targets) == ("2", "3")
    assert not parsed.blocking

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert all(operation.action is StructuralAction.REPEAL for operation in account.applied_operations)
    assert {path for path in account.changed_paths} >= {"section:2", "section:3"}


def test_bounded_article_insertion_range_is_typed_and_replays_each_target() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조부터 제3조까지를 각각 다음과 같이 신설한다. "
        "제2조 둘째 본문. 제3조 셋째 본문. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로",), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-range-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 둘째 본문.", "제3조 셋째 본문."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-range-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleInsertionGroupClaim)
    )

    assert claim.rule_id == "kr.replay.article_insertion.range.v1"
    assert claim.target_set.distribution.value == "range_each"
    assert tuple(target.article_label for target in claim.targets) == ("2", "3")
    assert any(
        finding.code == "kr.replay.article_insertion.range_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2


def test_bounded_article_replacement_range_is_typed() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제1조부터 제2조까지를 각각 다음과 같이 한다. "
        "제1조 새 첫 본문. 제2조 새 둘째 본문. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleReplacementGroupClaim)
    )

    assert claim.rule_id == "kr.replay.article_replacement.range.v1"
    assert claim.target_set.distribution.value == "range_each"
    assert tuple(target.article_label for target in claim.targets) == ("1", "2")
    assert len(claim.replacement_texts) == 2
    assert any(
        finding.code == "kr.replay.article_replacement.range_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )


def test_bare_whole_article_insertion_is_typed_and_replays_exactly() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조를 다음과 같이 신설한다. 제2조 새 본문이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로",), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로", "제2조 새 본문이다."), amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/insert-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleInsertionClaim)
    )

    assert len(claims) == 1
    assert claims[0].target.article_label == "2"
    account = replay_korean_quoted_replacement(pre, post, claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.INSERT
    assert "section:2" in account.changed_paths


def test_bare_whole_article_insertion_normalizes_full_text_dot_transport() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조를 다음과 같이 신설한다. "
        "제2조 (새·제목) 본문·이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로",), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-dot-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 (새ㆍ제목) 본문ㆍ이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-dot-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanArticleInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_insertion.full_text_dot_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_structured_whole_article_insertion_parses_typed_paragraph_payload() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 신설한다. 제14조 (새 제목) ①새 첫 문장. ②새 둘째 문장. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=(), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-structured-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_article_xml(
            article_text="제14조 (새 제목)",
            paragraphs=("①새 첫 문장.", "②새 둘째 문장."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-structured-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_insertion.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_structured_whole_article_insertion_parses_implicit_item_payload() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 신설한다. "
        "제14조(새 종류) 다음 각호와 같다. 1. 첫째 항목이다. 2. 둘째 항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=(), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-implicit-items-pre.xml",
    )
    post = parse_korean_law_xml(
        _article_items_xml(
            article_text="제14조(새 종류) 다음 각호와 같다.",
            item_texts=("첫째 항목이다.", "둘째 항목이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-implicit-items-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_insertion.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_variant_article_insertion_normalizes_heading_space_transport() -> None:
    """A 가지번호 article keeps its typed target across both heading surfaces."""

    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조의2를 다음과 같이 신설한다. "
        "제14조의2 (새 종류) 다음 각호와 같다. 1. 첫째·항목이다. "
        "2. 둘째·항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=(), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-variant-items-pre.xml",
    )
    post = parse_korean_law_xml(
        _article_items_xml(
            article_text="제14조의2(새 종류) 다음 각호와 같다.",
            item_texts=("첫째ㆍ항목이다.", "둘째ㆍ항목이다."),
            amendment_text=amendment,
            date="20190201",
            article_number="14",
            article_variant="2",
        ),
        source_locator="kr://fixture/insert-variant-items-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanArticleInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_insertion.heading_space_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert any(
        finding.code == "kr.replay.article_insertion.structured_dot_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_variant_article_replacement_normalizes_heading_whitespace_transport() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조의2를 다음과 같이 한다. "
        "제14조의2 (새 종류) 다음 각호가 있다. 1. 첫째 항목이다. "
        "2. 둘째 항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _article_items_xml(
            article_text="제14조의2(옛 종류)",
            item_texts=("옛 첫째 항목이다.", "옛 둘째 항목이다."),
            amendment_text="",
            date="20190101",
            article_number="14",
            article_variant="2",
        ),
        source_locator="kr://fixture/replace-variant-whitespace-pre.xml",
    )
    post = parse_korean_law_xml(
        _article_items_xml(
            article_text="제14조의2(새종류)다음각호가있다.",
            item_texts=("첫째 항목이다.", "둘째 항목이다."),
            amendment_text=amendment,
            date="20190201",
            article_number="14",
            article_variant="2",
        ),
        source_locator="kr://fixture/replace-variant-whitespace-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanArticleReplacementClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_replacement.heading_whitespace_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_implicit_item_payload_with_nested_marker_stays_blocked() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조를 다음과 같이 신설한다. "
        "제14조(새 종류) 다음 각호와 같다. 1. 첫째 항목이다. 가. 깊은 항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=(), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-implicit-items-nested-pre.xml",
    )
    post = parse_korean_law_xml(
        _article_items_xml(
            article_text="제14조(새 종류) 다음 각호와 같다.",
            item_texts=("첫째 항목이다. 가. 깊은 항목이다.",),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-implicit-items-nested-post.xml",
    )
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(amendment).claims
        if isinstance(claim, KoreanArticleInsertionClaim)
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.article_insertion.structured_children_unowned"
        and finding.blocking
        for finding in account.findings
    )


def test_coordinated_whole_article_insertion_is_typed_and_replays_each_target() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조 및 제3조를 각각 다음과 같이 신설한다. "
        "제2조 새 본문이다. 제3조 둘째 본문이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로",), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-group-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 새 본문이다.", "제3조 둘째 본문이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-group-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleInsertionGroupClaim)
    )

    assert len(claims) == 1
    claim = claims[0]
    assert claim.rule_id == "kr.replay.article_insertion.group.v1"
    assert tuple(target.article_label for target in claim.targets) == ("2", "3")
    assert not parsed.blocking

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert all(operation.action is StructuralAction.INSERT for operation in account.applied_operations)
    assert {path for path in account.changed_paths} >= {"section:2", "section:3"}


def test_plural_whole_article_insertion_without_each_is_typed_and_replays() -> None:
    """Older Gazette prose distributes a plural header without ``각각``."""

    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조 및 제3조를 다음과 같이 신설한다. "
        "제2조 새 본문이다. 제3조 둘째 본문이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("제1조 그대로",), amendment_text="", date="20190101"),
        source_locator="kr://fixture/insert-coordinated-without-each-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 새 본문이다.", "제3조 둘째 본문이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/insert-coordinated-without-each-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleInsertionGroupClaim)
    )

    assert len(claims) == 1
    claim = claims[0]
    assert claim.rule_id == "kr.replay.article_insertion.coordinated.v1"
    assert claim.target_set.distribution.value == "coordinated_each"
    assert tuple(target.article_label for target in claim.targets) == ("2", "3")
    assert any(
        finding.code == "kr.replay.article_insertion.coordinated_typed.v1"
        and not finding.blocking
        for finding in parsed.findings
    )
    assert not parsed.blocking

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.strict_status is KoreanStrictStatus.BLOCKED
    assert account.target_exact
    assert len(account.applied_operations) == 2


def test_plural_whole_article_insertion_without_each_rejects_missing_body() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제2조 및 제3조를 다음과 같이 신설한다. 제2조 하나만 있다. 부칙"
    )

    assert not any(isinstance(claim, KoreanArticleInsertionGroupClaim) for claim in parsed.claims)
    assert any(
        finding.code == "kr.replay.article_insertion.group_unparsed"
        and finding.blocking
        for finding in parsed.findings
    )


def test_coordinated_whole_article_replacement_is_typed_and_replays_each_target() -> None:
    amendment = (
        "다중조문 시험법령 일부를 개정한다. "
        "제2조 및 제3조를 각각 다음과 같이 한다. "
        "제2조 새 본문이다. 제3조 둘째 본문이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 옛 본문이다.", "제3조 옛 본문이다."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/replace-group-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 새 본문이다.", "제3조 둘째 본문이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/replace-group-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleReplacementGroupClaim)
    )

    assert len(claims) == 1
    claim = claims[0]
    assert claim.rule_id == "kr.replay.article_replacement.group.v1"
    assert tuple(target.article_label for target in claim.targets) == ("2", "3")
    assert not parsed.blocking

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert all(operation.action is StructuralAction.REPLACE for operation in account.applied_operations)
    assert {path for path in account.changed_paths} >= {"section:2", "section:3"}


def test_structured_whole_article_insertion_remains_a_typed_residual() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조를 다음과 같이 신설한다. 제2조 (새 제목) ① 첫째 문장이다. 1. 중첩 항목. 가. 중첩 목. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert not any(isinstance(claim, KoreanArticleInsertionClaim) for claim in parsed.claims)
    assert any(
        finding.code == "kr.replay.article_insertion.structured_body_unparsed"
        and finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.parametrize(
    "amendment",
    (
        (
            "다중조문 시험법령 일부를 다음과 같이 개정한다. "
            "제2조제1항에 제3호를 다음과 같이 신설한다. 3. 새 호이다. 부칙"
        ),
        (
            "다중조문 시험법령 일부를 다음과 같이 개정한다. "
            "제2조제1항을 다음과 같이 한다. ① 새 문단이다. 부칙"
        ),
    ),
)
def test_child_operation_does_not_inflate_whole_article_prefilter(
    amendment: str,
) -> None:
    """Child targets stay in their typed lane, not the bare-article lane."""

    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert parsed.claims
    assert not any(
        finding.code
        in {
            "kr.replay.article_replacement.structured_body_unparsed",
            "kr.replay.article_insertion.structured_body_unparsed",
        }
        for finding in parsed.findings
    )


def test_child_insertion_list_is_not_misclassified_as_article_insertion_group() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제2조제1항에 제3호 및 제4호를 각각 다음과 같이 신설한다. "
        "부칙"
    )

    assert not any(isinstance(claim, KoreanArticleInsertionGroupClaim) for claim in parsed.claims)
    assert not any(
        finding.code == "kr.replay.article_insertion.group_unparsed"
        for finding in parsed.findings
    )


def test_child_replacement_list_is_not_misclassified_as_article_replacement_group() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 개정한다. "
        "제2조제1항에 제3호 및 제4호를 각각 다음과 같이 한다. "
        "3. 첫째 4. 둘째 부칙"
    )

    assert not any(
        isinstance(claim, KoreanArticleReplacementGroupClaim) for claim in parsed.claims
    )
    assert not any(
        finding.code == "kr.replay.article_replacement.group_unparsed"
        for finding in parsed.findings
    )


def test_repeal_range_without_distribution_marker_remains_a_typed_residual() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. 제2조 내지 제4조를 삭제한다. 부칙"
    )

    assert not any(isinstance(claim, KoreanArticleRepealClaim) for claim in parsed.claims)
    assert parsed.blocking


def test_article_repeal_range_is_typed_and_replays_each_target() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제2조 내지 제4조를 각각 삭제한다. 부칙"
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 본문", "제3조 본문", "제4조 본문"),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/repeal-range-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(
            article_texts=("제1조 그대로", "제2조 삭제", "제3조 삭제", "제4조 삭제"),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/repeal-range-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanArticleRepealClaim)
    assert claim.rule_id == "kr.replay.article_repeal.range.v1"
    assert tuple(target.article_label for target in claim.targets) == ("2", "3", "4")
    assert any(
        finding.code == "kr.replay.article_repeal.range_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 3
    assert {path for path in account.changed_paths} >= {
        "section:2",
        "section:3",
        "section:4",
    }


def test_single_scoped_repeal_is_typed_and_removes_only_the_named_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항제2호를 삭제한다. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20190101"),
        source_locator="kr://fixture/scoped-repeal-pre.xml",
    )
    post_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text=amendment, date="20190201")
    post_raw = post_raw.replace(
        "<호><호번호>2.</호번호><호내용>두 번째 항목</호내용></호>".encode(),
        "<호><호번호>2.</호번호><호내용>2. 삭제 &lt;2019.2.1&gt;</호내용></호>".encode(),
    )
    post = parse_korean_law_xml(
        post_raw,
        source_locator="kr://fixture/scoped-repeal-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedRepealClaim)
    assert claim.target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
        ("item", "2"),
    )
    assert any(
        marker.tag == "repeal_placeholder"
        for article in post.articles
        for node in article.walk()
        if node.label == "2."
        for marker in node.markers
    )
    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.REPEAL
    assert "section:14/paragraph:1/item:2" in account.changed_paths
    assert "section:14/paragraph:1/item:1" not in account.changed_paths


def test_coordinated_scoped_repeal_is_typed_and_removes_each_named_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항제2호 및 제3호를 각각 삭제한다. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20190101"),
        source_locator="kr://fixture/scoped-repeal-group-pre.xml",
    )
    post_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text=amendment, date="20190201")
    post_raw = post_raw.replace(
        "<호><호번호>2.</호번호><호내용>두 번째 항목</호내용></호>".encode(),
        "<호><호번호>2.</호번호><호내용>2. 삭제 &lt;2019.2.1&gt;</호내용></호>".encode(),
    ).replace(
        f"<호><호번호>3.</호번호><호내용>{REPLAY_OLD_ITEM}</호내용></호>".encode(),
        "<호><호번호>3.</호번호><호내용>3. 삭제 &lt;2019.2.1&gt;</호내용></호>".encode(),
    )
    post = parse_korean_law_xml(
        post_raw,
        source_locator="kr://fixture/scoped-repeal-group-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedRepealClaim)
    assert claim.rule_id == "kr.replay.scoped_repeal.group.v1"
    assert tuple(target.item for target in claim.targets) == ("2", "3")
    assert not parsed.blocking

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert {path for path in account.changed_paths} >= {
        "section:14/paragraph:1/item:2",
        "section:14/paragraph:1/item:3",
    }


def test_context_resolved_scoped_repeal_is_typed_and_replays_the_antecedent_child() -> None:
    amendment = (
        '다중조문 시험법령 일부를 다음과 같이 개정한다. '
        '제14조중 "옛"을 "새"로 하고, 동조제1항을 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20190101"),
        source_locator="kr://fixture/scoped-repeal-shorthand-pre.xml",
    )
    post_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text=amendment, date="20190201").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항><항번호>①</항번호><항내용>① 삭제 &lt;2019.2.1&gt;</항내용>",
    )
    post = parse_korean_law_xml(
        post_raw.encode("utf-8"),
        source_locator="kr://fixture/scoped-repeal-shorthand-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedRepealClaim)
    )
    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.scoped_repeal.shorthand.v1"
    assert claims[0].target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
    )
    assert any(
        finding.code == "kr.replay.scoped_repeal.context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert "section:14/paragraph:1" in account.changed_paths


def test_same_article_context_scoped_repeal_is_typed_and_replays_the_antecedent_child() -> None:
    amendment = (
        '다중조문 시험법령 일부를 다음과 같이 개정한다. '
        '제14조중 "옛"을 "새"로 하고, 같은 조 제1항을 삭제한다. 부칙'
    )
    pre = parse_korean_law_xml(
        _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20190101"),
        source_locator="kr://fixture/scoped-repeal-same-article-pre.xml",
    )
    post_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text=amendment, date="20190201").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항><항번호>①</항번호><항내용>① 삭제 &lt;2019.2.1&gt;</항내용>",
    )
    post = parse_korean_law_xml(
        post_raw.encode("utf-8"),
        source_locator="kr://fixture/scoped-repeal-same-article-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedRepealClaim)
    )
    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.scoped_repeal.same_article.v1"
    assert claims[0].target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
    )

    account = replay_korean_quoted_replacement(pre, post, claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact


def test_scoped_repeal_range_is_typed_and_continuation_remains_residual() -> None:
    ranged = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. 제10조제2항 내지 제3항을 각각 삭제한다. 부칙"
    )
    continued = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. 제10조제2항을 삭제하고, 제10조제3항을 삭제한다. 부칙"
    )

    assert len(ranged.claims) == 1
    assert isinstance(ranged.claims[0], KoreanScopedRepealClaim)
    assert ranged.claims[0].rule_id == "kr.replay.scoped_repeal.range.v1"
    assert tuple(target.paragraph for target in ranged.claims[0].targets) == ("2", "3")
    assert any(
        finding.code == "kr.replay.scoped_repeal.range_expanded"
        for finding in ranged.findings
    )
    assert not ranged.blocking
    assert continued.blocking

    implicit_distribution = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. 제10조제2항 및 제3항을 삭제한다. 부칙"
    )
    assert not implicit_distribution.claims
    assert implicit_distribution.blocking


def test_flat_scoped_replacement_is_typed_and_replays_only_the_named_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항제3호를 다음과 같이 한다. 3. 새 항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. 옛 항목이다.", amendment_text="", date="20190101"),
        source_locator="kr://fixture/scoped-replacement-pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text="3. 새 항목이다.", amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/scoped-replacement-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedReplacementClaim)
    assert claim.target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
        ("item", "3"),
    )
    assert not parsed.findings

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.REPLACE
    assert "section:14/paragraph:1/item:3" in account.changed_paths
    assert "section:14/paragraph:1/item:1" not in account.changed_paths


def test_grouped_scoped_replacement_is_typed_and_replays_each_named_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항 및 제2항을 각각 다음과 같이 한다. "
        "① 새 첫째 문단이다. ② 새 둘째 문단이다. 부칙"
    )

    def source_xml(date: str, first: str, second: str, amendment_text: str) -> bytes:
        return f'''<법령 법령키="001075{date}">
  <기본정보><법령ID>010775</법령ID><공포일자>{date}</공포일자>
    <공포번호>36452</공포번호><법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분></기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>제14조(시험)</조문내용>
    <항><항번호>①</항번호><항내용>{first}</항내용></항>
    <항><항번호>②</항번호><항내용>{second}</항내용></항>
  </조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>'''.encode()

    pre = parse_korean_law_xml(
        source_xml("20190101", "옛 첫째 문단이다.", "옛 둘째 문단이다.", ""),
        source_locator="kr://fixture/scoped-replacement-group-pre.xml",
    )
    post = parse_korean_law_xml(
        source_xml("20190201", "① 새 첫째 문단이다.", "② 새 둘째 문단이다.", amendment),
        source_locator="kr://fixture/scoped-replacement-group-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedReplacementGroupClaim)
    assert tuple(target.paragraph for target in claim.targets) == ("1", "2")
    assert len(claim.replacement_texts) == 2
    assert any(
        finding.code == "kr.replay.scoped_replacement.group_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert {
        "section:14/paragraph:1",
        "section:14/paragraph:2",
    } <= set(account.changed_paths)


def test_scoped_replacement_range_is_typed_and_replays_each_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항 내지 제3항을 각각 다음과 같이 한다. "
        "① 새 첫째 문단이다. ② 새 둘째 문단이다. ③ 새 셋째 문단이다. 부칙"
    )

    def source_xml(date: str, values: tuple[str, str, str], amendment_text: str) -> bytes:
        paragraphs = "".join(
            f"<항><항번호>{label}</항번호><항내용>{value}</항내용></항>"
            for label, value in zip(("①", "②", "③"), values, strict=True)
        )
        return f'''<법령 법령키="001075{date}">
  <기본정보><법령ID>010775</법령ID><공포일자>{date}</공포일자>
    <공포번호>36452</공포번호><법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분></기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>제14조(시험)</조문내용>{paragraphs}
  </조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>'''.encode()

    pre = parse_korean_law_xml(
        source_xml(
            "20190101",
            ("옛 첫째 문단이다.", "옛 둘째 문단이다.", "옛 셋째 문단이다."),
            "",
        ),
        source_locator="kr://fixture/scoped-replacement-range-pre.xml",
    )
    post = parse_korean_law_xml(
        source_xml(
            "20190201",
            ("① 새 첫째 문단이다.", "② 새 둘째 문단이다.", "③ 새 셋째 문단이다."),
            amendment,
        ),
        source_locator="kr://fixture/scoped-replacement-range-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedReplacementGroupClaim)
    assert claim.rule_id == "kr.replay.scoped_replacement.range.v1"
    assert tuple(target.paragraph for target in claim.targets) == ("1", "2", "3")
    assert claim.replacement_texts == (
        "① 새 첫째 문단이다.",
        "② 새 둘째 문단이다.",
        "③ 새 셋째 문단이다.",
    )
    assert any(
        finding.code == "kr.replay.scoped_replacement.range_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 3
    assert {
        "section:14/paragraph:1",
        "section:14/paragraph:2",
        "section:14/paragraph:3",
    } <= set(account.changed_paths)


def test_scoped_replacement_range_requires_each_distribution() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항 내지 제3항을 다음과 같이 한다. "
        "① 새 첫째 문단이다. ② 새 둘째 문단이다. ③ 새 셋째 문단이다. 부칙"
    )

    assert not any(
        isinstance(claim, KoreanScopedReplacementGroupClaim) for claim in parsed.claims
    )
    assert any(
        finding.code == "kr.replay.scoped_replacement.unparsed" and finding.blocking
        for finding in parsed.findings
    )


def test_unparsed_family_finding_carries_the_uncovered_clause_witness() -> None:
    """Residual evidence must not collapse to the amendment's first 400 chars."""

    amendment = (
        "가" * 500
        + " 제14조제1항 및 제2항을 각각 다음과 같이 한다. ① 새다. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    finding = next(
        finding
        for finding in parsed.findings
        if finding.code == "kr.replay.scoped_replacement.group_unparsed"
    )
    assert "제14조제1항 및 제2항" in finding.source_snippet
    assert finding.source_snippet != amendment[:400]


def test_context_scoped_replacement_group_requires_a_typed_article_antecedent() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        '제23조 중 "옛말"을 "새말"로 하고, 동조제1호 및 제2호를 각각 다음과 같이 한다. '
        "1. 첫째다. 2. 둘째다. 부칙"
    )
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedReplacementGroupClaim)
    )
    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.scoped_replacement.group_shorthand.v1"
    assert any(
        finding.code == "kr.replay.scoped_replacement.group_context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )

    orphan = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "동조제1호 및 제2호를 각각 다음과 같이 한다. 1. 첫째다. 2. 둘째다. 부칙"
    )
    assert not any(
        isinstance(claim, KoreanScopedReplacementGroupClaim)
        for claim in orphan.claims
    )
    assert orphan.blocking


def test_scoped_replacement_group_resolves_explicit_then_dongjo_target() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제14조제1항제1호 및 동조제2항제1호를 각각 다음과 같이 한다. "
        "1. 첫째 항목이다. 1. 둘째 항목이다. 부칙"
    )

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedReplacementGroupClaim)
    )
    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.scoped_replacement.group_shorthand.v1"
    assert tuple(
        (target.article, target.paragraph, target.item, target.subitem)
        for target in claims[0].targets
    ) == (("14", "1", "1", None), ("14", "2", "1", None))
    assert any(
        finding.code == "kr.replay.scoped_replacement.group_context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )


def test_scoped_replacement_stops_before_unowned_proviso_operation() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제6조제3항을 다음과 같이 한다. ③ 첫째 문단이다. "
        "제7조제4항 단서를 다음과 같이 한다. 다만, 별도 문언이다. 부칙"
    )

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedReplacementClaim)
    )
    assert len(claims) == 1
    assert claims[0].target.address().path == (("section", "6"), ("paragraph", "3"))
    assert "제7조제4항" not in claims[0].replacement_text
    assert any(
        finding.code == "kr.replay.batch.trailing_operative_residual" and finding.blocking
        for finding in parsed.findings
    )


def test_structured_scoped_replacement_with_numeric_items_is_typed_and_replays() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항을 다음과 같이 한다. "
        "① 새 문단이다. 1. 첫째·항목이다. 2. 둘째·항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="옛 문단이다.",
            item_texts=("옛 첫째 항목이다.", "옛 둘째 항목이다."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/scoped-replacement-structured-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="새 문단이다.",
            item_texts=("첫째ㆍ항목이다.", "둘째ㆍ항목이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/scoped-replacement-structured-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedReplacementClaim)
    )

    assert len(claims) == 1
    account = replay_korean_quoted_replacement(pre, post, claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.scoped_replacement.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert any(
        finding.code.endswith("structured_dot_transport.v1")
        and not finding.blocking
        for finding in account.findings
    )


def test_flat_scoped_replacement_can_remove_prior_typed_items() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항을 다음과 같이 한다. ① 새 문단이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="옛 문단이다.",
            item_texts=("옛 첫째 항목이다.", "옛 둘째 항목이다."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/scoped-flat-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="새 문단이다.",
            item_texts=(),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/scoped-flat-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.scoped_replacement.flat_replaces_structured.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_scoped_all_children_replacement_expands_item_set_and_replays() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항 각호를 다음과 같이 한다. "
        "1. 새 첫째·항목이다. 2. 새 둘째 항목이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="공통 문단이다.",
            item_texts=("옛 첫째 항목이다.", "옛 둘째 항목이다."),
            amendment_text="",
            date="20190101",
        ),
        source_locator="kr://fixture/scoped-all-children-pre.xml",
    )
    post = parse_korean_law_xml(
        _structured_scoped_xml(
            paragraph_text="공통 문단이다.",
            item_texts=("새 첫째ㆍ항목이다.", "새 둘째 항목이다."),
            amendment_text=amendment,
            date="20190201",
        ),
        source_locator="kr://fixture/scoped-all-children-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedReplacementGroupClaim)
    assert claim.rule_id == "kr.replay.scoped_replacement.all_children.v1"
    assert claim.target_set.distribution.value == "all_children"
    assert tuple(target.item for target in claim.targets) == ("1", "2")
    assert any(
        finding.code == "kr.replay.scoped_replacement.all_children_expanded.v1"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert any(
        finding.code.endswith("structured_dot_transport.v1")
        and not finding.blocking
        for finding in account.findings
    )


def test_scoped_all_children_replacement_rejects_nonsequential_items() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항 각호를 다음과 같이 한다. 1. 첫째다. 3. 셋째다. 부칙"
    )

    assert not parsed.claims
    assert any(
        finding.code == "kr.replay.scoped_replacement.all_children_unparsed"
        and finding.blocking
        for finding in parsed.findings
    )


def test_structured_scoped_body_stops_before_later_article_body_operation() -> None:
    amendment = (
        "법령 일부를 다음과 같이 개정한다. "
        "제14조제1항을 다음과 같이 한다. ① 새 문단이다. 1. 첫째다. "
        "2. 둘째다. 제58조 본문중 \"옛말\"을 \"새말\"로 한다. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claim = next(
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedReplacementClaim)
    )

    assert claim.replacement_text.endswith("2. 둘째다.")
    assert "제58조" not in claim.replacement_text
    assert not any(
        finding.code == "kr.replay.scoped_replacement.unparsed"
        and finding.blocking
        for finding in parsed.findings
    )


def test_structured_scoped_replacement_with_nested_subitem_remains_a_typed_residual() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항을 다음과 같이 한다. "
        "① 새 문단이다. 1. 중첩 항목이다. 가. 더 깊은 항목이다. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert not any(isinstance(claim, KoreanScopedReplacementClaim) for claim in parsed.claims)
    assert any(
        finding.code == "kr.replay.scoped_replacement.unparsed" and finding.blocking
        for finding in parsed.findings
    )


def test_scoped_replacement_continuation_is_not_narrowed_to_one_child() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제14조제1항제3호를 다음과 같이 하고, 제14조제1항제4호도 다음과 같이 한다. 부칙"
    )

    assert not any(isinstance(claim, KoreanScopedReplacementClaim) for claim in parsed.claims)
    assert parsed.blocking


def test_flat_scoped_insertion_is_typed_and_replays_only_the_new_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항을 다음과 같이 신설한다. ② 새 문단이다. 부칙"
    )
    pre = parse_korean_law_xml(
        _xml(item_text="3. 기존 항목이다.", amendment_text="", date="20190101"),
        source_locator="kr://fixture/scoped-insertion-pre.xml",
    )
    post_raw = _xml(
        item_text="3. 기존 항목이다.", amendment_text=amendment, date="20190201"
    ).decode("utf-8")
    post_raw = post_raw.replace(
        "</항>\n    </조문단위>",
        "</항><항><항번호>②</항번호><항내용>② 새 문단이다.</항내용></항>\n    </조문단위>",
    ).encode("utf-8")
    post = parse_korean_law_xml(
        post_raw,
        source_locator="kr://fixture/scoped-insertion-post.xml",
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedInsertionClaim)
    assert claim.target.address().path == (("section", "14"), ("paragraph", "2"))
    assert not parsed.findings

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.INSERT
    assert "section:14/paragraph:2" in account.changed_paths
    assert "section:14/paragraph:1" not in account.changed_paths


def test_flat_scoped_insertion_routes_past_an_earlier_article_in_preamble() -> None:
    amendment = (
        "법령 일부를 다음과 같이 개정한다. 제1조 (시행일) 본문이다. "
        "제32조에 제6항을 다음과 같이 신설한다. "
        "⑥ 새로운 내용이다. ② 내지 ③ <생략>"
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanScopedInsertionClaim)
    assert claim.target.address().path == (("section", "32"), ("paragraph", "6"))
    assert not parsed.blocking
    assert [finding.code for finding in parsed.findings] == [
        "kr.replay.batch.editorial_omission_tail"
    ]


def test_scoped_insertion_with_missing_pre_parent_is_accounted_not_raised() -> None:
    amendment = "제47조에 제3항을 다음과 같이 신설한다. ③새로운 내용."

    def source_xml(date: str, *, include_article: bool) -> bytes:
        article = (
            "<조문단위 조문키=\"0047\"><조문번호>47</조문번호>"
            "<조문내용>제47조</조문내용><항><항번호>③</항번호>"
            "<항내용>새로운 내용</항내용></항></조문단위>"
            if include_article
            else ""
        )
        return f'''<법령 법령키="001075{date}">
  <기본정보><법령ID>010775</법령ID><공포일자>{date}</공포일자>
    <공포번호>1</공포번호><법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>시험</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분></기본정보>
  <조문>{article}</조문>
  <개정문><개정문내용>{amendment}</개정문내용></개정문>
</법령>'''.encode()

    pre = parse_korean_law_xml(
        source_xml("20000101", include_article=False),
        source_locator="kr://fixture/scoped-insertion-missing-parent-pre.xml",
    )
    post = parse_korean_law_xml(
        source_xml("20010101", include_article=True),
        source_locator="kr://fixture/scoped-insertion-missing-parent-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    assert len(parsed.claims) == 1

    account = replay_korean_quoted_replacement(pre, post, parsed.claims[0])

    assert account.replay_status is KoreanReplayStatus.BLOCKED
    assert any(
        finding.code == "kr.replay.replayed_target_unresolved"
        for finding in account.findings
    )
    assert account.target_digests
    assert account.target_digests[0].replayed_sha256 == ""


def test_scoped_insertion_shorthand_uses_only_explicit_preceding_article_context() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        '제14조제1항 중 "옛 문장"을 "새 문장"으로 하고, '
        "동조에 제2항을 다음과 같이 신설한다. ② 새 문단이다. 부칙"
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    insertion_claims = [
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedInsertionClaim)
    ]
    assert len(insertion_claims) == 1
    claim = insertion_claims[0]
    assert claim.target.address().path == (("section", "14"), ("paragraph", "2"))
    assert claim.rule_id == "kr.replay.scoped_insertion.shorthand.v1"
    assert any(
        finding.code == "kr.replay.scoped_insertion.context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )

    no_context = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "동조에 제2항을 다음과 같이 신설한다. ② 새 문단이다. 부칙"
    )
    assert not any(
        isinstance(claim, KoreanScopedInsertionClaim) for claim in no_context.claims
    )
    assert no_context.blocking


def test_scoped_insertion_citation_range_does_not_create_a_residual() -> None:
    """A cited ``제N항부터 제M항까지`` is not an insertion-range header."""

    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제25조제2항부터 제4항까지의 규정을 준용한다. "
        "제33조에 제10호를 다음과 같이 신설한다. 10. 새 항목이다. 부칙"
    )

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionClaim)
    )
    assert len(claims) == 1
    assert claims[0].target.address().path == (("section", "33"), ("item", "10"))
    assert not any(
        finding.code
        in {
            "kr.replay.scoped_insertion.unparsed",
            "kr.replay.scoped_insertion.range_unparsed",
            "kr.replay.scoped_insertion.group_unparsed",
        }
        for finding in parsed.findings
    )


def test_scoped_insertion_group_is_typed_and_replays_each_new_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조제1항에 제4호 및 제5호를 각각 다음과 같이 신설한다. "
        "4. 넷째 항목이다. 5. 다섯째 항목이다. 부칙"
    )

    def source_xml(date: str, *, include_new: bool) -> bytes:
        children = (
            '<호><호번호>1.</호번호><호내용>1. 첫째 항목이다.</호내용></호>'
            '<호><호번호>2.</호번호><호내용>2. 둘째 항목이다.</호내용></호>'
            '<호><호번호>3.</호번호><호내용>3. 셋째 항목이다.</호내용></호>'
        )
        if include_new:
            children += (
                '<호><호번호>4.</호번호><호내용>4. 넷째 항목이다.</호내용></호>'
                '<호><호번호>5.</호번호><호내용>5. 다섯째 항목이다.</호내용></호>'
            )
        return f'''<법령 법령키="001075{date}">
  <기본정보><법령ID>010775</법령ID><공포일자>{date}</공포일자>
    <공포번호>36452</공포번호><법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분></기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>제14조(시험)</조문내용>
    <항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당한다.</항내용>{children}</항>
  </조문단위></조문>
  <개정문><개정문내용>{amendment}</개정문내용></개정문>
</법령>'''.encode()

    pre = parse_korean_law_xml(
        source_xml("20190101", include_new=False),
        source_locator="kr://fixture/scoped-insertion-group-pre.xml",
    )
    post = parse_korean_law_xml(
        source_xml("20190201", include_new=True),
        source_locator="kr://fixture/scoped-insertion-group-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
    )
    assert len(claims) == 1
    claim = claims[0]
    assert claim.rule_id == "kr.replay.scoped_insertion.group.v1"
    assert tuple(target.item for target in claim.targets) == ("4", "5")
    assert any(
        finding.code == "kr.replay.scoped_insertion.group_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert {
        "section:14/paragraph:1/item:4",
        "section:14/paragraph:1/item:5",
    } <= set(account.changed_paths)


def test_context_scoped_insertion_group_requires_a_typed_article_antecedent() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        '제14조제1항 중 "옛 문장"을 "새 문장"으로 하고, '
        "같은 조 제1항에 제4호 및 제5호를 각각 다음과 같이 신설한다. "
        "4. 넷째다. 5. 다섯째다. 부칙"
    )
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
    )
    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.scoped_insertion.group_shorthand.v1"
    assert any(
        finding.code == "kr.replay.scoped_insertion.group_context_inferred"
        and not finding.blocking
        for finding in parsed.findings
    )

    orphan = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "같은 조 제1항에 제4호 및 제5호를 각각 다음과 같이 신설한다. "
        "4. 넷째다. 5. 다섯째다. 부칙"
    )
    assert not any(
        isinstance(claim, KoreanScopedInsertionGroupClaim) for claim in orphan.claims
    )
    assert orphan.blocking


def test_whole_article_body_stops_before_later_child_operation() -> None:
    amendment = (
        "법령 일부를 다음과 같이 개정한다. "
        "제4조를 다음과 같이 한다. 제4조 (새 본문) 새 문장이다. "
        '제5조제2항중 "옛 문장"을 "새 문장"으로 한다. 부칙'
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert any(isinstance(claim, KoreanArticleReplacementClaim) for claim in parsed.claims)
    assert any(isinstance(claim, KoreanQuotedReplacementClaim) for claim in parsed.claims)
    assert not any(
        finding.code == "kr.replay.article_replacement.structured_body_unparsed"
        for finding in parsed.findings
    )


def test_structured_scoped_insertion_with_numeric_items_is_typed_and_replays() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항을 다음과 같이 신설한다. "
        "② 새 문단이다. 1. 첫째 항목이다. 2. 둘째 항목이다. 부칙"
    )
    def source_xml(date: str, *, include_new: bool, amendment_text: str) -> bytes:
        paragraphs = (
            "<항><항번호>①</항번호><항내용>① 기존 문단이다.</항내용>"
            "<호><호번호>1.</호번호><호내용>1. 기존 첫째 항목이다.</호내용></호></항>"
        )
        if include_new:
            paragraphs += (
                "<항><항번호>②</항번호><항내용>② 새 문단이다.</항내용>"
                "<호><호번호>1.</호번호><호내용>1. 첫째 항목이다.</호내용></호>"
                "<호><호번호>2.</호번호><호내용>2. 둘째 항목이다.</호내용></호></항>"
            )
        return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001075{date}">
  <기본정보><법령ID>010775</법령ID><공포일자>{date}</공포일자>
    <공포번호>36452</공포번호><법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분></기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>제14조(시험)</조문내용>{paragraphs}</조문단위></조문>
  <개정문><개정문내용>{amendment_text}</개정문내용></개정문>
</법령>'''.encode()

    pre = parse_korean_law_xml(
        source_xml("20190101", include_new=False, amendment_text=""),
        source_locator="kr://fixture/scoped-insertion-structured-pre.xml",
    )
    post = parse_korean_law_xml(
        source_xml("20190201", include_new=True, amendment_text=amendment),
        source_locator="kr://fixture/scoped-insertion-structured-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedInsertionClaim)
    )

    assert len(claims) == 1
    account = replay_korean_quoted_replacement(pre, post, claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.scoped_insertion.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_structured_scoped_insertion_with_nested_subitem_remains_a_typed_residual() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항을 다음과 같이 신설한다. "
        "② 새 문단이다. 1. 중첩 항목이다. 가. 더 깊은 항목이다. 부칙"
    )

    assert not any(isinstance(claim, KoreanScopedInsertionClaim) for claim in parsed.claims)
    assert any(
        finding.code == "kr.replay.scoped_insertion.unparsed" and finding.blocking
        for finding in parsed.findings
    )


def test_scoped_insertion_range_remains_a_typed_residual() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항 내지 제4항을 다음과 같이 신설한다. ② 새 문단이다. 부칙"
    )

    assert not any(isinstance(claim, KoreanScopedInsertionClaim) for claim in parsed.claims)
    assert parsed.blocking


def test_scoped_insertion_range_is_typed_and_replays_each_new_child() -> None:
    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항 내지 제4항을 다음과 같이 신설한다. "
        "② 둘째 문단이다. ③ 셋째 문단이다. ④ 넷째 문단이다. 부칙"
    )

    def source_xml(date: str, *, include_new: bool) -> bytes:
        children = (
            "<항><항번호>①</항번호><항내용>첫째 문단이다.</항내용></항>"
        )
        if include_new:
            children += (
                "<항><항번호>②</항번호><항내용>② 둘째 문단이다.</항내용></항>"
                "<항><항번호>③</항번호><항내용>③ 셋째 문단이다.</항내용></항>"
                "<항><항번호>④</항번호><항내용>④ 넷째 문단이다.</항내용></항>"
            )
        return f'''<법령 법령키="001075{date}">
  <기본정보><법령ID>010775</법령ID><공포일자>{date}</공포일자>
    <공포번호>36452</공포번호><법종구분 법종구분코드="A0008">대통령령</법종구분>
    <법령명_한글>다중조문 시험법령</법령명_한글><시행일자>{date}</시행일자>
    <제개정구분>일부개정</제개정구분></기본정보>
  <조문><조문단위 조문키="0014001"><조문번호>14</조문번호>
    <조문내용>제14조(시험)</조문내용>{children}</조문단위></조문>
  <개정문><개정문내용>{amendment}</개정문내용></개정문>
</법령>'''.encode()

    pre = parse_korean_law_xml(
        source_xml("20190101", include_new=False),
        source_locator="kr://fixture/scoped-insertion-range-pre.xml",
    )
    post = parse_korean_law_xml(
        source_xml("20190201", include_new=True),
        source_locator="kr://fixture/scoped-insertion-range-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
    )
    assert len(claims) == 1
    claim = claims[0]
    assert claim.rule_id == "kr.replay.scoped_insertion.range.v1"
    assert tuple(target.paragraph for target in claim.targets) == ("2", "3", "4")
    assert len(claim.insertion_texts) == 3
    assert any(
        finding.code == "kr.replay.scoped_insertion.range_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 3
    assert {
        "section:14/paragraph:2",
        "section:14/paragraph:3",
        "section:14/paragraph:4",
    } <= set(account.changed_paths)


def test_scoped_insertion_range_does_not_split_on_nested_item_marker() -> None:
    """A paragraph's ``3.`` item cannot steal the next paragraph boundary."""

    amendment = (
        "다중조문 시험법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항 내지 제4항을 다음과 같이 신설한다. "
        "② 둘째 문단이다. 1. 첫째 항목이다. 2. 둘째 항목이다. "
        "③ 셋째 문단이다. ④ 넷째 문단이다. 부칙"
    )

    parsed = parse_korean_quoted_replacement_batch(amendment)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
    )

    assert len(claims) == 1
    claim = claims[0]
    assert tuple(target.paragraph for target in claim.targets) == ("2", "3", "4")
    assert claim.insertion_texts[0].startswith("② 둘째 문단이다.")
    assert "2. 둘째 항목이다." in claim.insertion_texts[0]
    assert claim.insertion_texts[1] == "③ 셋째 문단이다."
    assert claim.insertion_texts[2] == "④ 넷째 문단이다."
    assert not any(
        finding.code == "kr.replay.scoped_insertion.range_unparsed"
        for finding in parsed.findings
    )


def test_scoped_insertion_range_stops_before_coordinated_article_operation() -> None:
    parsed = parse_korean_quoted_replacement_batch(
        "법령 일부를 다음과 같이 개정한다. "
        "제14조에 제2항 내지 제4항을 다음과 같이 신설한다. "
        "② 둘째 문단이다. ③ 셋째 문단이다. ④ 넷째 문단이다. "
        "제21조의3 및 제21조의5를 각각 다음과 같이 한다. "
        "제21조의3 (보수교육계획) 본문이다."
    )

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
    )
    assert len(claims) == 1
    assert tuple(claim.insertion_texts for claim in claims) == (
        ("② 둘째 문단이다.", "③ 셋째 문단이다.", "④ 넷째 문단이다."),
    )
    assert not any(
        finding.code == "kr.replay.scoped_insertion.range_unparsed"
        for finding in parsed.findings
    )


def test_corpus_shaped_grouped_replacement_replays_exactly_but_is_strict_blocked() -> None:
    pre = parse_korean_law_xml(
        _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20191008"),
        source_locator="kr://fixture/210754.xml",
        mst="210754",
    )
    post = parse_korean_law_xml(
        _xml(item_text=REPLAY_NEW_ITEM, amendment_text=AMENDMENT, date="20260630"),
        source_locator="kr://fixture/287547.xml",
        mst="287547",
    )
    parsed = parse_korean_quoted_replacement(post.amendment_text)
    assert parsed.claim is not None

    account = replay_korean_quoted_replacement(pre, post, parsed.claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.strict_status is KoreanStrictStatus.BLOCKED
    assert len(account.operations) == 3
    assert account.target is not None
    assert str(account.target) == "section:14/paragraph:1/item:3"
    assert "section:14/paragraph:1/item:3" in account.changed_paths
    assert not any("item:1" in path or "item:2" in path for path in account.changed_paths)
    assert any(finding.code == "kr.replay.gazette_witness_missing" for finding in account.findings)

    witnessed = replay_korean_quoted_replacement(
        pre,
        post,
        parsed.claim,
        gazette_witness=KoreanGazetteWitness(
            locator="kr://fixture/gazette.pdf",
            sha256=hashlib.sha256(b"gazette witness").hexdigest(),
            byte_length=len(b"gazette witness"),
        ),
        chain_witness=KoreanRevisionChainWitness(
            pre_locator=pre.source_locator,
            post_locator=post.source_locator,
            history_locator="kr://fixture/history.json",
            sha256=hashlib.sha256(b"history witness").hexdigest(),
            byte_length=len(b"history witness"),
        ),
    )
    assert witnessed.replay_status is KoreanReplayStatus.EXACT
    assert witnessed.strict_status is KoreanStrictStatus.EXACT


def test_implicit_paragraph_item_target_replays_through_typed_container_marker() -> None:
    amendment = (
        '질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. '
        '제14조제3호 중 "제5호,"를 "제7호ㆍ제9호ㆍ제10호,"로 한다.'
    )
    pre_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20191008").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항>",
    ).encode("utf-8")
    post_item = REPLAY_OLD_ITEM.replace("제5호,", "제7호ㆍ제9호ㆍ제10호,")
    post_raw = _xml(item_text=post_item, amendment_text=amendment, date="20260630").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항>",
    ).encode("utf-8")
    pre = parse_korean_law_xml(pre_raw, source_locator="kr://fixture/implicit-pre.xml")
    post = parse_korean_law_xml(post_raw, source_locator="kr://fixture/implicit-post.xml")
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    assert parsed.claims[0].target.address().path == (("section", "14"), ("item", "3"))
    account = replay_korean_quoted_replacement(pre, post, parsed.claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert "section:14/item:3" in account.changed_paths


def test_explicit_paragraph_item_target_replays_through_typed_container_marker() -> None:
    amendment = (
        '질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. '
        '제14조제1항제3호 중 "제5호,"를 "제7호ㆍ제9호ㆍ제10호,"로 한다.'
    )
    pre_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20191008").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항>",
    ).encode("utf-8")
    post_item = REPLAY_OLD_ITEM.replace("제5호,", "제7호ㆍ제9호ㆍ제10호,")
    post_raw = _xml(item_text=post_item, amendment_text=amendment, date="20260630").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항>",
    ).encode("utf-8")
    pre = parse_korean_law_xml(
        pre_raw,
        source_locator="kr://fixture/explicit-implicit-pre.xml",
    )
    post = parse_korean_law_xml(
        post_raw,
        source_locator="kr://fixture/explicit-implicit-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)

    assert len(parsed.claims) == 1
    assert parsed.claims[0].target.address().path == (
        ("section", "14"),
        ("paragraph", "1"),
        ("item", "3"),
    )
    account = replay_korean_quoted_replacement(pre, post, parsed.claims[0])

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert [operation.target.path for operation in account.applied_operations] == [
        (("section", "14"), ("item", "3"))
    ]
    assert any(
        finding.code == "kr.replay.target_resolution.implicit_paragraph_container.v1"
        and not finding.blocking
        for finding in account.findings
    )


def test_explicit_paragraph_text_target_lowers_through_typed_container_marker() -> None:
    amendment = (
        '질서위반행위규제법 시행령 일부를 다음과 같이 개정한다. '
        '제14조제1항 중 "제5호,"를 "제7호ㆍ제9호ㆍ제10호,"로 한다.'
    )
    pre_raw = _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20191008").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항>",
    ).encode("utf-8")
    post_item = REPLAY_OLD_ITEM.replace("제5호,", "제7호ㆍ제9호ㆍ제10호,")
    post_raw = _xml(item_text=post_item, amendment_text=amendment, date="20260630").decode(
        "utf-8"
    ).replace(
        "<항><항번호>①</항번호><항내용>다음 각 호의 어느 하나에 해당하는 자에게 과태료를 부과한다.</항내용>",
        "<항>",
    ).encode("utf-8")
    pre = parse_korean_law_xml(
        pre_raw,
        source_locator="kr://fixture/explicit-paragraph-pre.xml",
    )
    post = parse_korean_law_xml(
        post_raw,
        source_locator="kr://fixture/explicit-paragraph-post.xml",
    )
    claim = parse_korean_quoted_replacement_batch(amendment).claims[0]

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert [operation.target.path for operation in account.applied_operations] == [
        (("section", "14"), ("item", "3"))
    ]
    assert any(
        finding.code == "kr.replay.target_resolution.implicit_paragraph_container.v1"
        and not finding.blocking
        for finding in account.findings
    )
    assert any(
        finding.code == "kr.replay.text_target.descendant_unique.v1"
        and not finding.blocking
        for finding in account.findings
    )
    composed = replay_korean_claim_batch(pre, post, (claim,))
    assert composed.replay_status is KoreanReplayStatus.EXACT


def test_target_set_replay_requires_and_covers_each_explicit_target() -> None:
    amendment = (
        '다중조문 시험법령 일부를 다음과 같이 개정한다. '
        '제1조 및 제2조 중 "옛말"을 각각 "새말"로 한다.'
    )
    pre = parse_korean_law_xml(
        _multi_article_xml(article_texts=("옛말", "옛말"), amendment_text="", date="20190101"),
        source_locator="kr://fixture/multi-pre.xml",
    )
    post = parse_korean_law_xml(
        _multi_article_xml(article_texts=("새말", "새말"), amendment_text=amendment, date="20190201"),
        source_locator="kr://fixture/multi-post.xml",
    )
    parsed = parse_korean_quoted_replacement_batch(amendment)
    assert len(parsed.claims) == 1
    claim = parsed.claims[0]
    assert isinstance(claim, KoreanQuotedReplacementClaim)
    assert claim.target_set is not None

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.EXACT
    assert account.target_exact
    assert len(account.target_digests) == 2
    assert len(account.applied_operations) == 2


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_target_set_witness_is_typed_without_implicit_expansion() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/10054.xml") or b"",
            source_locator="kr://legalize/cache/detail/10054.xml",
            mst="10054",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    target_set_claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim) and claim.target_set is not None
    )
    assert target_set_claims
    assert len(target_set_claims[0].targets) == 13
    assert target_set_claims[0].rule_id == "kr.replay.quoted_replacement.target_set.v1"


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_cited_article_does_not_hijack_shorthand_context() -> None:
    from farchive import Farchive

    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/10056.xml") or b"",
            source_locator="kr://legalize/cache/detail/10056.xml",
            mst="10056",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    shorthand_claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.rule_id == "kr.replay.quoted_replacement.shorthand.v1"
        and "동기 및 그 횟수" in claim.clause_text
    )

    assert len(shorthand_claims) == 1
    assert shorthand_claims[0].target.address().path == (
        ("section", "40"),
        ("paragraph", "4"),
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_single_replacement_target_list_witness_is_typed() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/10118.xml") or b"",
            source_locator="kr://legalize/cache/detail/10118.xml",
            mst="10118",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    assert any(
        finding.code == "kr.replay.target_group.single_replacement_distribution"
        for finding in parsed.findings
    )
    assert any(
        claim.rule_id == "kr.replay.quoted_replacement.target_set.single_replacement.v1"
        for claim in parsed.claims
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_nested_quote_witness_is_typed_without_truncation() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/10082.xml") or b"",
            source_locator="kr://legalize/cache/detail/10082.xml",
            mst="10082",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim) and "의료법" in claim.clause_text
    )

    assert claims
    assert claims[0].replacements[0].new_text == '의료법(이하 "법"이라 한다)'


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_same_target_continuation_deletion_witness_is_typed_and_target_exact() -> None:
    from farchive import Farchive

    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/10051.xml"
        post_locator = "kr://legalize/cache/detail/10052.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10051",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10052",
        )
    finally:
        archive.close()

    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target.article == "16"
        and claim.target.item == "1"
    )
    assert claim.rule_id == "kr.replay.quoted_replacement.continuation_deletion.v1"
    assert claim.continuation_deletions == ("동력자원부",)

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert any(
        finding.code
        == "kr.replay.quoted_replacement.continuation_deletion.list_separator_cleanup.v1"
        and not finding.blocking
        for finding in account.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_middle_dot_transport_variant_witness_is_typed_and_target_exact() -> None:
    from farchive import Farchive

    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/10058.xml"
        post_locator = "kr://legalize/cache/detail/10059.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10058",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10059",
        )
    finally:
        archive.close()

    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target.article == "21"
    )
    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.dot_variant.v1"
        and not finding.blocking
        for finding in account.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_new_dot_payload_witness_is_typed_and_target_exact() -> None:
    from farchive import Farchive

    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/10066.xml"
        post_locator = "kr://legalize/cache/detail/10067.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10066",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10067",
        )
    finally:
        archive.close()

    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target.address().path == (("section", "2"), ("item", "1"))
    )
    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_replacement.dot_payload_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_all_children_replacement_witness_is_typed_and_target_exact() -> None:
    from farchive import Farchive

    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/10057.xml"
        post_locator = "kr://legalize/cache/detail/10058.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10057",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10058",
        )
    finally:
        archive.close()

    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedReplacementGroupClaim)
        and claim.rule_id == "kr.replay.scoped_replacement.all_children.v1"
    )
    assert tuple(target.item for target in claim.targets) == ("1", "2")

    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 2
    assert any(
        finding.code == "kr.replay.article_scoped_replacement.structured_dot_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_quoted_deletion_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10082.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10082",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanQuotedDeletionClaim)
    )
    assert any(
        claim.target.address().path == (
            ("section", "30"),
            ("paragraph", "1"),
            ("item", "1"),
        )
        and claim.deleted_text == "또는 병원"
        for claim in claims
    )
    assert any(
        finding.code == "kr.replay.quoted_deletion.typed"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_quoted_insertion_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10084.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10084",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanQuotedInsertionClaim)
    )
    claim = next(
        claim
        for claim in claims
        if claim.target.article_label == "17" and claim.target.paragraph == "2"
    )
    assert claim.anchor_text == "공유수면매립법 제14조"
    assert claim.insertion_text == "및 공유수면관리법 제7조"
    assert claim.placement == "after"
    assert any(
        finding.code == "kr.replay.quoted_insertion.typed"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_same_child_shorthand_witness_is_typed() -> None:
    """The 1995/05131 source uses ``동호중`` after an explicit item clause."""

    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10084.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10084",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target.address().path == (
            ("section", "2"),
            ("item", "8"),
        )
    )
    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.quoted_replacement.shorthand.v1"
    assert [
        (replacement.old_text, replacement.new_text)
        for replacement in claims[0].replacements
    ] == [
        ("수산제조업자", "수산물가공업자"),
        ("수산제조업", "수산물가공업"),
    ]
    assert not any(
        finding.code == "kr.replay.quoted_replacement.same_child_shorthand_unparsed"
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_quoted_renumber_continuation_witness_is_typed() -> None:
    """The 1995/05131 source carries a paragraph relabel after replacements."""

    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10084.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10084",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.continuation_renumber is not None
    )

    claim = next(
        claim
        for claim in claims
        if claim.target.address().path == (("section", "28"), ("paragraph", "3"))
    )
    renumber = claim.continuation_renumber
    assert renumber is not None
    assert renumber.destination.address().path == (
        ("section", "28"),
        ("paragraph", "4"),
    )
    assert any(
        finding.code == "kr.replay.quoted_replacement.renumber_typed.v1"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_adjacent_quoted_replacement_witness_is_typed() -> None:
    """The 1993/8561 source omits a comma between two same-target replacements."""

    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10087.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10087",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target.address().path == (
            ("section", "95"),
            ("paragraph", "2"),
        )
        and claim.replacements
        and claim.replacements[0].old_text == "보정을"
    )

    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.quoted_replacement.adjacent_sequence.v1"
    assert [replacement.old_text for replacement in claims[0].replacements] == [
        "보정을",
        "별지 제59호서식",
    ]
    assert any(
        finding.code == "kr.replay.quoted_replacement.adjacent_sequence.v1"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_mixed_explicit_dongjo_target_group_is_typed() -> None:
    """The 1993/8561 source inherits an explicit article for a target list."""

    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10087.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10087",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.rule_id == "kr.replay.quoted_replacement.target_set.context_inferred.v1"
        and tuple(target.address().path for target in claim.targets)
        == (
            (("section", "46"), ("paragraph", "1"), ("item", "2")),
            (("section", "46"), ("paragraph", "2"), ("item", "2")),
        )
    )

    assert len(claims) == 1
    assert any(
        finding.code == "kr.replay.quoted_replacement.context_inferred"
        and not finding.blocking
        and "제46조" in finding.source_snippet
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_same_child_shorthand_after_middle_marker_is_migration_residual() -> None:
    """The 1970/5450 source keeps a renumbered ``동항중`` residual owned."""

    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10114.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10114",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    assert not any(
        isinstance(claim, KoreanQuotedDeletionClaim)
        and claim.target.address().path == (("section", "11"), ("paragraph", "2"))
        for claim in parsed.claims
    )
    finding = next(
        finding
        for finding in parsed.findings
        if finding.code == "kr.replay.quoted_replacement.same_child_shorthand_unparsed"
    )
    assert finding.blocking
    assert "제11조중 제2항" in finding.source_snippet


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_scoped_insertion_range_with_nested_items_is_typed() -> None:
    """The 1995/14666 witness carries numbered items inside paragraph 2."""

    from farchive import Farchive

    pre_locator = "kr://legalize/cache/detail/10055.xml"
    post_locator = "kr://legalize/cache/detail/10056.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10055",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10056",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
        and claim.target.article == "8"
    )
    assert len(claims) == 1
    claim = claims[0]
    assert claim.rule_id == "kr.replay.scoped_insertion.range.v1"
    assert tuple(target.paragraph for target in claim.targets) == ("2", "3", "4")
    assert "1." in claim.insertion_texts[0]
    assert "3." in claim.insertion_texts[0]
    assert not any(
        finding.code == "kr.replay.scoped_insertion.range_unparsed"
        for finding in parsed.findings
    )
    account = replay_korean_quoted_replacement(pre, post, claim)
    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 3
    assert account.strict_status is KoreanStrictStatus.BLOCKED


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_scoped_insertion_citation_range_is_not_classified_as_an_operation() -> None:
    """The 2010/102413 witness has a cited range before a real insertion."""

    from farchive import Farchive

    locator = "kr://legalize/cache/detail/102413.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="102413",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    assert any(
        isinstance(claim, KoreanScopedInsertionClaim)
        and claim.target.address().path == (("section", "33"), ("item", "10"))
        for claim in parsed.claims
    )
    assert not any(
        finding.code
        in {
            "kr.replay.scoped_insertion.unparsed",
            "kr.replay.scoped_insertion.range_unparsed",
            "kr.replay.scoped_insertion.group_unparsed",
        }
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_quoted_insertion_whitespace_transport_witness_is_target_exact() -> None:
    """The 10109→10110 witness preserves the source-space transport seam."""

    from farchive import Farchive

    pre_locator = "kr://legalize/cache/detail/10109.xml"
    post_locator = "kr://legalize/cache/detail/10110.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10109",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10110",
        )
    finally:
        archive.close()
    claim = next(
        claim
        for claim in parse_korean_quoted_replacement_batch(post.amendment_text).claims
        if isinstance(claim, KoreanQuotedInsertionClaim)
        and claim.target.address().path == (("section", "12"), ("paragraph", "1"))
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.target_exact
    assert any(
        finding.code == "kr.replay.quoted_insertion.whitespace_transport.v1"
        and not finding.blocking
        for finding in account.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_each_occurrence_replacement_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/103592.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="103592",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target.article_label == "14"
        and claim.target.paragraph == "2"
    )
    assert len(claims) == 1
    assert claims[0].replace_all_occurrences
    assert claims[0].replacements[0].old_text == "보건복지가족부령"


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_coordinated_quoted_insertion_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10110.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10110",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedInsertionGroupClaim)
        and claim.target.article_label == "4"
        and claim.target.paragraph == "3"
    )
    assert len(claims) == 1
    assert len(claims[0].insertions) == 5
    assert claims[0].insertions[0].anchor_text == "각종연구직렬과"
    assert claims[0].insertions[-1].insertion_text == "·선박표식·수산·수산지도"
    assert any(
        finding.code == "kr.replay.quoted_insertion.group_typed"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_shorthand_quoted_replacement_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10106.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10106",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.rule_id == "kr.replay.quoted_replacement.shorthand.v1"
    )
    assert len(claims) == 2
    assert [claim.target.paragraph for claim in claims] == ["2", "2"]
    assert [claim.target.article_label for claim in claims] == ["2", "3"]


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_shorthand_quoted_replacement_group_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10056.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10056",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    groups = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.target_set is not None
        and claim.target.article_label == "17"
        and claim.target_set.targets[0].paragraph == "2"
    )
    assert len(groups) == 1
    assert [target.paragraph for target in groups[0].targets] == ["2", "4"]
    assert groups[0].rule_id == "kr.replay.quoted_replacement.target_set.v1"


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_flat_scoped_insertion_witness_after_preamble_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10101.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10101",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionClaim)
        and claim.target.article_label == "32"
        and claim.target.paragraph == "6"
    )
    assert len(claims) == 1
    assert not any(
        finding.code == "kr.replay.scoped_insertion.unparsed"
        and "제32조에 제6항" in finding.source_snippet
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_article_repeal_witness_is_typed_and_target_exact() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/251.xml"
        post_locator = "kr://legalize/cache/detail/252.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="251",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="252",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleRepealClaim)
    )

    assert any(claim.target.article_label == "24" for claim in claims)
    claim = next(claim for claim in claims if claim.target.article_label == "24")
    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.REPEAL
    assert any(finding.code == "kr.replay.gazette_witness_missing" for finding in account.findings)


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_scoped_repeal_witness_is_typed_without_scope_widening() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/10068.xml") or b"",
            source_locator="kr://legalize/cache/detail/10068.xml",
            mst="10068",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanScopedRepealClaim)
    )
    assert any(
        claim.target.article_label == "10" and claim.target.paragraph == "2"
        for claim in claims
    )
    assert all(claim.target.item is None or claim.target.item.isdigit() for claim in claims)


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_article_insertion_witness_is_typed_and_target_exact() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/123.xml"
        post_locator = "kr://legalize/cache/detail/124.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="123",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="124",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claims = tuple(
        claim for claim in parsed.claims if isinstance(claim, KoreanArticleInsertionClaim)
    )

    claim = next(claim for claim in claims if claim.target.article_label == "4의2")
    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert account.applied_operations[0].action is StructuralAction.INSERT
    assert any(finding.code == "kr.replay.gazette_witness_missing" for finding in account.findings)


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_coordinated_article_insertion_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10087.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10087",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleInsertionGroupClaim)
    )
    assert len(claims) == 1
    assert tuple(target.article_label for target in claims[0].targets) == ("74의2", "74의3")
    assert any(
        finding.code == "kr.replay.article_insertion.group_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )
    assert not any(
        finding.code == "kr.replay.article_insertion.group_unparsed"
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_plural_coordinated_article_insertion_without_each_is_typed() -> None:
    """Real 1978 Gazette text omits 각각 for a plural article insertion."""

    from farchive import Farchive

    pre_locator = "kr://legalize/cache/detail/10221.xml"
    post_locator = "kr://legalize/cache/detail/10222.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10221",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10222",
        )
    finally:
        archive.close()

    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleInsertionGroupClaim)
        and claim.rule_id == "kr.replay.article_insertion.coordinated.v1"
        and tuple(target.article_label for target in claim.targets) == ("14의2", "14의3")
    )

    assert len(claims) == 1
    assert any(
        finding.code == "kr.replay.article_insertion.coordinated_typed.v1"
        and not finding.blocking
        for finding in parsed.findings
    )
    assert not any(
        finding.code == "kr.replay.article_insertion.structured_body_unparsed"
        for finding in parsed.findings
    )

    account = replay_korean_quoted_replacement(pre, post, claims[0])

    assert account.target_exact
    assert account.replay_status in {KoreanReplayStatus.EXACT, KoreanReplayStatus.TARGET_EXACT}
    assert len(account.applied_operations) == 2


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_coordinated_article_replacement_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/10336.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10336",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleReplacementGroupClaim)
    )
    assert len(claims) == 1
    assert tuple(target.article_label for target in claims[0].targets) == ("3", "4")
    assert any(
        finding.code == "kr.replay.article_replacement.group_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )
    assert not any(
        finding.code == "kr.replay.article_replacement.group_unparsed"
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_structured_article_item_replacement_witness_is_typed() -> None:
    from farchive import Farchive

    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        pre_locator = "kr://legalize/cache/detail/10081.xml"
        post_locator = "kr://legalize/cache/detail/10082.xml"
        pre = parse_korean_law_xml(
            archive.get(pre_locator) or b"",
            source_locator=pre_locator,
            mst="10081",
        )
        post = parse_korean_law_xml(
            archive.get(post_locator) or b"",
            source_locator=post_locator,
            mst="10082",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(post.amendment_text)
    claim = next(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanArticleReplacementClaim)
        and claim.target.article_label == "40"
    )

    account = replay_korean_quoted_replacement(pre, post, claim)

    assert account.target_exact
    assert any(
        finding.code == "kr.replay.article_replacement.structured_body_typed.v1"
        and not finding.blocking
        for finding in account.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_scoped_replacement_range_witness_is_typed() -> None:
    from farchive import Farchive

    locator = "kr://legalize/cache/detail/102316.xml"
    archive = Farchive(_KOREA_FARCHIVE, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="102316",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)

    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedReplacementGroupClaim)
        and claim.rule_id == "kr.replay.scoped_replacement.range.v1"
        and claim.target.article_label == "43"
    )
    assert len(claims) == 1
    assert tuple(target.paragraph for target in claims[0].targets) == ("2", "3", "4")
    assert any(
        finding.code == "kr.replay.scoped_replacement.range_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_scoped_insertion_group_witness_is_typed() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        locator = "kr://legalize/cache/detail/10200.xml"
        state = parse_korean_law_xml(
            archive.get(locator) or b"",
            source_locator=locator,
            mst="10200",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    claims = tuple(
        claim
        for claim in parsed.claims
        if isinstance(claim, KoreanScopedInsertionGroupClaim)
    )

    assert len(claims) == 1
    assert claims[0].rule_id == "kr.replay.scoped_insertion.group.v1"
    assert tuple(target.item for target in claims[0].targets) == ("3", "4")
    assert any(
        finding.code == "kr.replay.scoped_insertion.group_expanded"
        and not finding.blocking
        for finding in parsed.findings
    )


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_article_heading_witness_is_typed_without_body_scope_widening() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        state = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/10087.xml") or b"",
            source_locator="kr://legalize/cache/detail/10087.xml",
            mst="10087",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement_batch(state.amendment_text)
    claims = tuple(
        claim for claim in parsed.claims if claim.rule_id == "kr.replay.heading_replacement.v1"
    )

    assert claims
    assert any(claim.target.article == "6" for claim in claims)
    assert all(claim.target.paragraph is None for claim in claims)


def test_replay_keeps_post_divergence_visible() -> None:
    pre = parse_korean_law_xml(
        _xml(item_text=REPLAY_OLD_ITEM, amendment_text="", date="20191008"),
        source_locator="kr://fixture/pre.xml",
    )
    post = parse_korean_law_xml(
        _xml(item_text=REPLAY_NEW_ITEM + " 추가", amendment_text=AMENDMENT, date="20260630"),
        source_locator="kr://fixture/post-divergent.xml",
    )
    parsed = parse_korean_quoted_replacement(post.amendment_text)
    assert parsed.claim is not None

    account = replay_korean_quoted_replacement(pre, post, parsed.claim)

    assert account.replay_status is KoreanReplayStatus.DIVERGENT
    assert account.strict_status is KoreanStrictStatus.BLOCKED
    assert any(finding.code == "kr.replay.post_state_divergence" for finding in account.findings)


@pytest.mark.skipif(
    not _KOREA_FARCHIVE.exists(),
    reason="secondary-disk Korean farchive is only available in the live acquisition environment",
)
def test_live_real_corpus_target_replay_is_exact_but_not_strict() -> None:
    from farchive import Farchive

    path = _KOREA_FARCHIVE
    archive = Farchive(path, readonly=True)
    try:
        pre = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/281157.xml") or b"",
            source_locator="kr://legalize/cache/detail/281157.xml",
            mst="281157",
        )
        post = parse_korean_law_xml(
            archive.get("kr://legalize/cache/detail/283555.xml") or b"",
            source_locator="kr://legalize/cache/detail/283555.xml",
            mst="283555",
        )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement(post.amendment_text)
    assert parsed.claim is not None

    account = replay_korean_quoted_replacement(pre, post, parsed.claim)

    assert account.replay_status is KoreanReplayStatus.TARGET_EXACT
    assert account.target_exact
    assert len(account.applied_operations) == 1
    assert account.strict_status is KoreanStrictStatus.BLOCKED
