from __future__ import annotations

import json

from lawvm.korea.history_witness import (
    KoreanHistoryWitnessCache,
    KoreanHistoryWitnessStatus,
    history_locator_for_title,
    resolve_korean_revision_chain_witness,
)
from lawvm.korea.observed_state import parse_korean_law_xml


class _Archive:
    def __init__(self, values: dict[str, bytes]) -> None:
        self.values = values

    def get(self, locator: str, *, at=None) -> bytes | None:
        del at
        return self.values.get(locator)


def _state(*, locator: str, date: str, number: str, title: str = "시험법령"):
    raw = f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="law-{date}-{number}">
  <기본정보>
    <법령ID>001234</법령ID><공포일자>{date}</공포일자>
    <공포번호>{number}</공포번호><법령명_한글>{title}</법령명_한글>
    <시행일자>{date}</시행일자><제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="article-1"><조문번호>1</조문번호>
    <조문내용>내용</조문내용></조문단위></조문>
</법령>'''.encode()
    return parse_korean_law_xml(raw, source_locator=locator)


def _history_row(*, date: str, number: str, title: str = "시험법령") -> dict[str, object]:
    return {
        "commit": {
            "message": (
                f"법률: {title} (일부개정)\n\n"
                f"법령 전문: https://www.law.go.kr/법령/{title}\n"
                f"공포일자: {date[:4]}-{date[4:6]}-{date[6:]} | 공포번호: {number}"
            ),
        }
    }


def _released_history_row(*, date: str, number: str, title: str = "시험법령") -> dict[str, object]:
    return {
        "법령일련번호": number,
        "법령명한글": title,
        "제개정구분명": "일부개정",
        "법령구분": "대통령령",
        "공포번호": number,
        "공포일자": date,
        "시행일자": date,
    }


def test_history_witness_requires_unique_adjacent_coordinates() -> None:
    pre_locator = "kr://legalize/cache/detail/1.xml"
    post_locator = "kr://legalize/cache/detail/2.xml"
    pre = _state(locator=pre_locator, date="20000101", number="1")
    post = _state(locator=post_locator, date="20010101", number="2")
    history_locator = history_locator_for_title("시험법령")
    raw = json.dumps(
        [
            _history_row(date="20010101", number="2"),
            _history_row(date="20000101", number="1"),
        ],
        ensure_ascii=False,
    ).encode()

    resolution = resolve_korean_revision_chain_witness(
        _Archive({history_locator: raw}),
        pre,
        post,
    )

    assert resolution.status is KoreanHistoryWitnessStatus.VERIFIED
    assert resolution.witness is not None
    assert resolution.witness.pre_locator == pre_locator
    assert resolution.witness.post_locator == post_locator
    assert resolution.witness.history_locator == history_locator
    assert resolution.witness.byte_length == len(raw)


def test_history_witness_accepts_released_legalize_cache_rows() -> None:
    pre_locator = "kr://legalize/cache/detail/1.xml"
    post_locator = "kr://legalize/cache/detail/2.xml"
    pre = _state(locator=pre_locator, date="20000101", number="1", title="골재채취법시행령")
    post = _state(locator=post_locator, date="20010101", number="2", title="골재채취법시행령")
    history_locator = "kr://legalize/cache/history/골재채취법 시행령.json"
    raw = json.dumps(
        [
            _released_history_row(date="20000101", number="1", title="골재채취법시행령"),
            _released_history_row(date="20010101", number="2", title="골재채취법시행령"),
        ],
        ensure_ascii=False,
    ).encode()

    resolution = resolve_korean_revision_chain_witness(
        _Archive({history_locator: raw}),
        pre,
        post,
    )

    assert resolution.status is KoreanHistoryWitnessStatus.VERIFIED
    assert resolution.locator_rule_id == "kr.history.locator_suffix_spacing.v1"
    assert resolution.witness is not None


def test_history_witness_keeps_non_adjacent_revisions_unresolved() -> None:
    pre = _state(locator="kr://legalize/cache/detail/1.xml", date="20000101", number="1")
    post = _state(locator="kr://legalize/cache/detail/3.xml", date="20020101", number="3")
    history_locator = history_locator_for_title("시험법령")
    raw = json.dumps(
        [
            _history_row(date="20020101", number="3"),
            _history_row(date="20010101", number="2"),
            _history_row(date="20000101", number="1"),
        ],
        ensure_ascii=False,
    ).encode()

    resolution = resolve_korean_revision_chain_witness(
        _Archive({history_locator: raw}),
        pre,
        post,
    )

    assert resolution.status is KoreanHistoryWitnessStatus.UNRESOLVED
    assert resolution.reason == "history_revisions_not_adjacent"
    assert resolution.witness is None


def test_history_locator_uses_legalize_middle_dot_normalization() -> None:
    assert (
        history_locator_for_title("10·27법난 피해자의 명예회복 등에 관한 법률")
        == "kr://legalize/cache/history/10ㆍ27법난 피해자의 명예회복 등에 관한 법률.json"
    )


def test_history_witness_admits_compact_detail_title_against_spaced_history_filename() -> None:
    pre_locator = "kr://legalize/cache/detail/1.xml"
    post_locator = "kr://legalize/cache/detail/2.xml"
    pre = _state(locator=pre_locator, date="20000101", number="1", title="골재채취법시행령")
    post = _state(locator=post_locator, date="20010101", number="2", title="골재채취법시행령")
    history_locator = "kr://legalize/cache/history/골재채취법 시행령.json"
    raw = json.dumps(
        [_history_row(date="20010101", number="2", title="골재채취법 시행령"),
         _history_row(date="20000101", number="1", title="골재채취법 시행령")],
        ensure_ascii=False,
    ).encode()

    resolution = resolve_korean_revision_chain_witness(
        _Archive({history_locator: raw}),
        pre,
        post,
    )

    assert resolution.status is KoreanHistoryWitnessStatus.VERIFIED
    assert resolution.locator_rule_id == "kr.history.locator_suffix_spacing.v1"
    assert resolution.witness is not None
    assert resolution.witness.normalization_rule_id == resolution.locator_rule_id


def test_history_witness_cache_reuses_parsed_document_and_negative_locator() -> None:
    title = "골재채취법시행령"
    display_title = "골재채취법 시행령"
    pre = _state(locator="kr://legalize/cache/detail/1.xml", date="20000101", number="1", title=title)
    post = _state(locator="kr://legalize/cache/detail/2.xml", date="20010101", number="2", title=title)
    history_locator = "kr://legalize/cache/history/골재채취법 시행령.json"
    raw = json.dumps(
        [_history_row(date="20010101", number="2", title=display_title), _history_row(date="20000101", number="1", title=display_title)],
        ensure_ascii=False,
    ).encode()

    class _CountingArchive(_Archive):
        def __init__(self, values: dict[str, bytes]) -> None:
            super().__init__(values)
            self.get_calls = 0

        def get(self, locator: str, *, at=None) -> bytes | None:
            self.get_calls += 1
            return super().get(locator, at=at)

    archive = _CountingArchive({history_locator: raw})
    cache = KoreanHistoryWitnessCache()
    first = cache.resolve(archive, pre, post)
    second = cache.resolve(archive, pre, post)

    assert first.status is KoreanHistoryWitnessStatus.VERIFIED
    assert second.status is KoreanHistoryWitnessStatus.VERIFIED
    # One exact hit and one parsed history hit; the absent variant is cached
    # negatively rather than queried again.
    assert archive.get_calls == 2


def test_history_witness_cache_refreshes_negative_locator_after_live_arrival() -> None:
    title = "시험법령"
    pre = _state(locator="kr://legalize/cache/detail/1.xml", date="20000101", number="1", title=title)
    post = _state(locator="kr://legalize/cache/detail/2.xml", date="20010101", number="2", title=title)
    history_locator = history_locator_for_title(title)
    raw = json.dumps(
        [_history_row(date="20010101", number="2", title=title),
         _history_row(date="20000101", number="1", title=title)],
        ensure_ascii=False,
    ).encode()
    archive = _Archive({})
    cache = KoreanHistoryWitnessCache()

    first = cache.resolve(archive, pre, post)
    assert first.status is KoreanHistoryWitnessStatus.MISSING

    archive.values[history_locator] = raw
    cache.refresh_missing()
    second = cache.resolve(archive, pre, post)

    assert second.status is KoreanHistoryWitnessStatus.VERIFIED
    assert second.witness is not None


def test_history_witness_deduplicates_compact_and_display_titles() -> None:
    history_locator = "kr://legalize/cache/history/골재채취법 시행령.json"
    raw = json.dumps(
        [_history_row(date="20010101", number="2", title="골재채취법 시행령"),
         _history_row(date="20000101", number="1", title="골재채취법 시행령")],
        ensure_ascii=False,
    ).encode()
    pre = _state(locator="kr://legalize/cache/detail/1.xml", date="20000101", number="1", title="골재채취법시행령")
    post = _state(locator="kr://legalize/cache/detail/2.xml", date="20010101", number="2", title="골재채취법 시행령")

    resolution = resolve_korean_revision_chain_witness(_Archive({history_locator: raw}), pre, post)

    assert resolution.status is KoreanHistoryWitnessStatus.VERIFIED
