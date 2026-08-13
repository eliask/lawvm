"""Corpus-account tests for the Korean adjacent-snapshot replay benchmark."""

from __future__ import annotations

from datetime import datetime
import json
from typing import Any

import lawvm.korea.replay_benchmark as replay_benchmark_module
from lawvm.korea.history_witness import history_locator_for_title
from lawvm.korea.replay_benchmark import build_korean_replay_bench


class _Archive:
    def __init__(self, values: dict[str, bytes]) -> None:
        self.values = values

    def locators(self, pattern: str = "%") -> tuple[str, ...]:
        del pattern
        return tuple(self.values)

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None:
        del at
        return self.values.get(locator)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: datetime | None = None,
        storage_class: str | None = None,
        series_key: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        del data, observed_at, storage_class, series_key, metadata
        return locator


def _xml(*, date: str, text: str, amendment: str, number: str = "00001") -> bytes:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<법령 법령키="001234{date}{number}">
  <기본정보>
    <법령ID>001234</법령ID><공포일자>{date}</공포일자>
    <공포번호>{number}</공포번호><법령명_한글>시험법령</법령명_한글>
    <시행일자>{date}</시행일자><제개정구분>일부개정</제개정구분>
  </기본정보>
  <조문><조문단위 조문키="001{date}"><조문번호>1</조문번호>
    <조문내용>{text}</조문내용></조문단위></조문>
  <개정문><개정문내용>{amendment}</개정문내용></개정문>
</법령>'''.encode()


def test_adjacent_replay_benchmark_conserves_candidate_and_residual_accounting() -> None:
    pre = "kr://legalize/cache/detail/10000.xml"
    post = "kr://legalize/cache/detail/10001.xml"
    amendment = '시험법령 일부를 다음과 같이 개정한다. 제1조 중 "옛말"을 "새말"로 한다.'
    archive = _Archive(
        {
            pre: _xml(date="20000101", text="옛말", amendment=""),
            post: _xml(date="20010101", text="새말", amendment=amendment),
        }
    )

    metrics = build_korean_replay_bench(archive)

    assert metrics.locators_scanned == 2
    assert metrics.law_groups == 1
    assert metrics.adjacent_pairs == 1
    assert metrics.amendment_candidates == 1
    assert metrics.parse_claims == 1
    assert metrics.replay_attempts == 1
    assert metrics.exact_accounts == 1
    assert metrics.target_exact_accounts == 0
    assert metrics.composed_attempts == 1
    assert metrics.composed_exact_accounts == 1
    assert metrics.composed_divergent_accounts == 0
    assert metrics.composed_blocked_accounts == 0
    assert metrics.replay_error_rate == 0.0
    assert metrics.composed_error_rate == 0.0
    assert metrics.strict_error_rate == 1.0
    assert metrics.history_witness_coverage_rate == 0.0
    assert metrics.strict_exact_accounts == 0
    assert metrics.strict_blocked_accounts == 1
    assert metrics.history_witness_verified_pairs == 0
    assert metrics.history_witness_residual_pairs == 1
    assert dict(metrics.history_witness_rule_counts) == {}
    assert dict(metrics.residual_counts)["kr.replay.gazette_witness_missing"] == 1
    assert dict(metrics.residual_counts)["kr.replay.revision_chain_witness_missing"] == 1
    assert dict(metrics.residual_counts)["kr.replay_bench.history_locator_missing"] == 1
    assert metrics.continuation_required


def test_adjacent_replay_benchmark_admits_verified_history_witness() -> None:
    pre = "kr://legalize/cache/detail/10000.xml"
    post = "kr://legalize/cache/detail/10001.xml"
    amendment = '시험법령 일부를 다음과 같이 개정한다. 제1조 중 "옛말"을 "새말"로 한다.'
    history_locator = history_locator_for_title("시험법령")
    history = json.dumps(
        [
            {
                "commit": {
                    "message": "법률: 시험법령 (일부개정)\n공포일자: 20010101\n공포번호: 00002"
                }
            },
            {
                "commit": {
                    "message": "법률: 시험법령 (일부개정)\n공포일자: 20000101\n공포번호: 00001"
                }
            },
        ],
        ensure_ascii=False,
    ).encode()

    class _HistoryArchive(_Archive):
        def locators(self, pattern: str = "%") -> tuple[str, ...]:
            del pattern
            return (pre, post)

    archive = _HistoryArchive(
        {
            pre: _xml(date="20000101", text="옛말", amendment=""),
            post: _xml(date="20010101", text="새말", amendment=amendment, number="00002"),
            history_locator: history,
        }
    )

    metrics = build_korean_replay_bench(archive)

    assert metrics.history_witness_verified_pairs == 1
    assert metrics.history_witness_residual_pairs == 0
    assert metrics.history_witness_coverage_rate == 1.0
    assert dict(metrics.history_witness_rule_counts) == {"kr.history.locator_exact.v1": 1}
    residuals = dict(metrics.residual_counts)
    assert residuals.get("kr.replay.revision_chain_witness_missing", 0) == 0


def test_adjacent_benchmark_carries_post_state_into_next_pair(monkeypatch) -> None:
    first = "kr://legalize/cache/detail/10000.xml"
    second = "kr://legalize/cache/detail/10001.xml"
    third = "kr://legalize/cache/detail/10002.xml"
    amendment = '시험법령 일부를 다음과 같이 개정한다. 제1조 중 "옛말"을 "새말"로 한다.'
    archive = _Archive(
        {
            first: _xml(date="20000101", text="옛말", amendment="", number="00001"),
            second: _xml(date="20010101", text="새말", amendment=amendment, number="00002"),
            third: _xml(date="20020101", text="새말", amendment=amendment, number="00003"),
        }
    )
    original_observe = replay_benchmark_module.observe_korean_archive_locator
    observe_calls = 0

    def counting_observe(*args: Any, **kwargs: Any):
        nonlocal observe_calls
        observe_calls += 1
        return original_observe(*args, **kwargs)

    monkeypatch.setattr(
        replay_benchmark_module,
        "observe_korean_archive_locator",
        counting_observe,
    )

    metrics = build_korean_replay_bench(archive)

    assert metrics.adjacent_pairs == 2
    # Three identity observations plus three pair observations: the second
    # pair reuses ``second`` as its typed pre-state instead of reparsing it.
    assert observe_calls == 6


def test_adjacent_benchmark_refreshes_history_negative_cache(monkeypatch) -> None:
    first = "kr://legalize/cache/detail/10000.xml"
    second = "kr://legalize/cache/detail/10001.xml"
    third = "kr://legalize/cache/detail/10002.xml"
    history_locator = history_locator_for_title("시험법령")
    history = json.dumps(
        [
            {"commit": {"message": "법률: 시험법령\n공포일자: 20020101\n공포번호: 00003"}},
            {"commit": {"message": "법률: 시험법령\n공포일자: 20010101\n공포번호: 00002"}},
            {"commit": {"message": "법률: 시험법령\n공포일자: 20000101\n공포번호: 00001"}},
        ],
        ensure_ascii=False,
    ).encode()
    amendment = '시험법령 일부를 다음과 같이 개정한다. 제1조 중 "옛말"을 "새말"로 한다.'
    archive = _Archive(
        {
            first: _xml(date="20000101", text="옛말", amendment="", number="00001"),
            second: _xml(date="20010101", text="새말", amendment=amendment, number="00002"),
            third: _xml(date="20020101", text="새말", amendment=amendment, number="00003"),
        }
    )
    original_locators = archive.locators
    history_probes = 0

    def live_locators(pattern: str = "%") -> tuple[str, ...]:
        nonlocal history_probes
        values = original_locators(pattern)
        if pattern == "kr://legalize/cache/history/%.json":
            history_probes += 1
            if history_probes >= 2:
                archive.values[history_locator] = history
                return (*values, history_locator)
        return values

    monkeypatch.setattr(archive, "locators", live_locators)
    monkeypatch.setattr(replay_benchmark_module, "_HISTORY_REFRESH_EVERY_PAIRS", 1)

    metrics = build_korean_replay_bench(archive)

    assert metrics.history_witness_verified_pairs == 1
    assert metrics.history_witness_residual_pairs == 1
