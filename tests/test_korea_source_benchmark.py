"""Tests for the Korea observed-source benchmark/accounting seam."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast

from lawvm.korea.source_benchmark import (
    KoreanReceiptBenchArchive,
    KoreanSourceBenchArchive,
    build_korean_receipt_bench,
    build_korean_source_bench,
    korean_receipt_bench_manifest_bytes,
    korean_source_bench_manifest_bytes,
)
from tests.test_korea_observed_state import CORPUS_WITNESS_XML


@dataclass(frozen=True, slots=True)
class FakeSourceArchive:
    rows: dict[str, bytes | None]

    def locators(self, pattern: str = "%") -> list[str]:
        del pattern
        return list(self.rows)

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None:
        del at
        return self.rows.get(locator)


def test_source_bench_preserves_missing_invalid_and_parser_residual_counts() -> None:
    archive = FakeSourceArchive(
        {
            "kr://detail/a.xml": CORPUS_WITNESS_XML,
            "kr://detail/b.xml": "<법령>".encode("utf-8"),
            "kr://detail/missing.xml": None,
        }
    )

    metrics = build_korean_source_bench(cast(KoreanSourceBenchArchive, archive))

    assert metrics.locators_available == 3
    assert metrics.locators_scanned == 3
    assert metrics.source_reads_missing == 1
    assert metrics.valid_xml_documents == 1
    assert metrics.invalid_xml_documents == 1
    assert metrics.blocking_documents == 1
    assert metrics.blocking
    assert metrics.continuation_required
    assert metrics.source_read_rate == 2 / 3
    assert metrics.xml_valid_rate == 1 / 2
    assert dict(metrics.node_kind_counts)["article"] == 1
    assert dict(metrics.finding_counts)["kr.observe.xml_invalid"] == 1
    assert dict(metrics.source_error_counts)["kr.bench.source_missing"] == 1
    assert metrics.as_summary()["authority"] == "observed_source_witness_only"
    assert metrics.as_summary()["replay_operations"] == 0


def test_source_bench_limit_is_sorted_and_explicit() -> None:
    archive = FakeSourceArchive(
        {
            "kr://detail/z.xml": CORPUS_WITNESS_XML,
            "kr://detail/a.xml": CORPUS_WITNESS_XML,
        }
    )

    metrics = build_korean_source_bench(
        cast(KoreanSourceBenchArchive, archive),
        max_locators=1,
    )

    assert metrics.locators_available == 2
    assert metrics.locators_scanned == 1
    assert metrics.requested_limit == 1
    assert metrics.source_bytes == len(CORPUS_WITNESS_XML)


def test_source_bench_carries_mst_from_canonical_detail_locator() -> None:
    archive = FakeSourceArchive(
        {"kr://legalize/cache/detail/12345.xml": CORPUS_WITNESS_XML}
    )

    metrics = build_korean_source_bench(cast(KoreanSourceBenchArchive, archive))

    assert "kr.observe.mst_not_in_detail_xml" not in dict(metrics.finding_counts)


def test_source_bench_manifest_is_compact_aggregate_json() -> None:
    archive = FakeSourceArchive({"kr://detail/a.xml": CORPUS_WITNESS_XML})

    metrics = build_korean_source_bench(cast(KoreanSourceBenchArchive, archive))
    manifest = korean_source_bench_manifest_bytes(metrics).decode("utf-8")

    assert '"schema":"lawvm.kr.source_bench.v1"' in manifest
    assert '"authority":"observed_source_witness_only"' in manifest
    assert '"replay_operations":0' in manifest
    assert '"source_bytes":' in manifest


def test_receipt_bench_streams_valid_and_malformed_jsonl() -> None:
    receipt = (
        '{"run_id":"run-1","unit":"proxy_search","locator":"kr://search/1",'
        '"status":"rate_limited","bytes":12,"blocking":false,"status_code":429}\n'
        '{"run_id":"run-1","unit":"proxy_detail","locator":"kr://detail/1",'
        '"status":"stored","bytes":20,"blocking":false}\n'
        "not-json\n"
    ).encode("utf-8")
    archive = FakeSourceArchive({"kr://runs/run-1/receipts/000.jsonl": receipt})

    metrics = build_korean_receipt_bench(cast(KoreanReceiptBenchArchive, archive))

    assert metrics.receipt_lines == 3
    assert metrics.valid_receipts == 2
    assert metrics.malformed_receipts == 1
    assert metrics.blocking_receipts == 0
    assert metrics.non_success_rate == 0.5
    assert dict(metrics.status_counts)["rate_limited"] == 1
    assert dict(metrics.unit_counts)["proxy_search"] == 1
    assert dict(metrics.status_code_counts)["429"] == 1
    assert dict(metrics.malformed_reason_counts)["invalid_json"] == 1
    assert metrics.blocking
    assert metrics.continuation_required
    manifest = korean_receipt_bench_manifest_bytes(metrics).decode("utf-8")
    assert '"schema":"lawvm.kr.receipt_bench.v1"' in manifest
    assert '"authority":"acquisition_receipt_account_only"' in manifest
