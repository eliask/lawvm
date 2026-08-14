"""Bounded source-account metrics for the archived Korean detail rail.

The Legalize detail cache is a structured source witness, not a consolidated
oracle and not an amendment program.  This module therefore measures source
readability, observed-tree coverage, identity resolution, and typed residuals.
It deliberately does not call any of those quantities replay accuracy.  A
benchmark row is one archived detail locator; the parser is run once per row
and only counters are retained, so a full run is bounded by one XML document
plus the locator inventory.
"""

from __future__ import annotations

import json
import re
import sys
import time
from argparse import Namespace
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

from lawvm.korea.acquisition import KoreanArchive
from lawvm.korea.observed_state import (
    KoreanIdentityStatus,
    KoreanObservedNode,
    KoreanObservedState,
    parse_korean_law_xml,
)


class KoreanSourceBenchArchive(KoreanArchive, Protocol):
    """Read-only archive surface required by the source benchmark."""

    def locators(self, pattern: str = "%") -> Sequence[str]: ...


class KoreanReceiptBenchArchive(KoreanArchive, Protocol):
    """Read-only archive surface required by receipt aggregation."""

    def locators(self, pattern: str = "%") -> Sequence[str]: ...


_DETAIL_LOCATOR_RE = re.compile(r"^kr://legalize/cache/detail/(?P<mst>[0-9]+)\.xml$")


def _mst_from_detail_locator(locator: str) -> str | None:
    """Carry the acquisition MST coordinate into the observed parser.

    Legalize detail XML does not repeat its request coordinate.  The canonical
    archive locator is the source-side witness for that coordinate; extracting
    it here is metadata plumbing, not a legal identity or replay inference.
    Non-canonical test/adapter locators deliberately remain ``None`` and keep
    the parser's explicit residual.
    """

    match = _DETAIL_LOCATOR_RE.fullmatch(locator)
    return match.group("mst") if match is not None else None


def _ratio(numerator: int, denominator: int) -> float | None:
    """Return an explicit ratio, preserving an unattempted zero denominator."""

    return numerator / denominator if denominator else None


def _sorted_counts(counter: Counter[str]) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(counter.items()))


def _walk_nodes(state: KoreanObservedState) -> Sequence[KoreanObservedNode]:
    return tuple(node for root in state.nodes for node in root.walk())


@dataclass(frozen=True, slots=True)
class KoreanSourceBenchMetrics:
    """Complete aggregate account for one observed-source benchmark run."""

    pattern: str
    built_at: str
    requested_limit: int | None
    locators_available: int
    locators_scanned: int
    source_bytes: int
    source_reads_missing: int
    valid_xml_documents: int
    invalid_xml_documents: int
    identity_present_documents: int
    blocking_documents: int
    finding_documents: int
    clean_documents: int
    node_count: int
    identity_counts: tuple[tuple[str, int], ...]
    node_kind_counts: tuple[tuple[str, int], ...]
    finding_counts: tuple[tuple[str, int], ...]
    blocking_finding_counts: tuple[tuple[str, int], ...]
    source_error_counts: tuple[tuple[str, int], ...]
    identity_field_counts: tuple[tuple[str, int], ...]
    elapsed_seconds: float

    def __post_init__(self) -> None:
        if not self.pattern or not self.built_at:
            raise ValueError("KoreanSourceBenchMetrics requires pattern and built_at")
        for field_name in (
            "locators_available",
            "locators_scanned",
            "source_bytes",
            "source_reads_missing",
            "valid_xml_documents",
            "invalid_xml_documents",
            "identity_present_documents",
            "blocking_documents",
            "finding_documents",
            "clean_documents",
            "node_count",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if self.requested_limit is not None and self.requested_limit < 0:
            raise ValueError("requested_limit must be non-negative or None")
        if self.locators_scanned > self.locators_available:
            raise ValueError("locators_scanned cannot exceed locators_available")
        readable_documents = self.locators_scanned - self.source_reads_missing
        if self.valid_xml_documents + self.invalid_xml_documents != readable_documents:
            raise ValueError("XML document counters do not conserve readable source documents")
        if self.clean_documents + self.finding_documents != readable_documents:
            raise ValueError("finding document counters do not conserve readable source documents")
        if self.identity_present_documents > self.valid_xml_documents:
            raise ValueError("identity_present_documents cannot exceed valid XML documents")
        if sum(count for _, count in self.identity_counts) != self.node_count:
            raise ValueError("identity counters do not conserve observed nodes")
        if sum(count for _, count in self.node_kind_counts) != self.node_count:
            raise ValueError("node-kind counters do not conserve observed nodes")
        if sum(count for _, count in self.finding_counts) < sum(
            count for _, count in self.blocking_finding_counts
        ):
            raise ValueError("blocking findings cannot exceed all findings")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must be non-negative")

    @property
    def blocking(self) -> bool:
        """Whether the run contains source conditions that require follow-up."""

        return self.source_reads_missing > 0 or self.blocking_documents > 0

    @property
    def continuation_required(self) -> bool:
        """Whether any nonzero source residual/error keeps the work open."""

        return self.blocking or self.finding_documents > 0

    @property
    def source_read_rate(self) -> float | None:
        return _ratio(self.locators_scanned - self.source_reads_missing, self.locators_scanned)

    @property
    def xml_valid_rate(self) -> float | None:
        return _ratio(self.valid_xml_documents, self.locators_scanned - self.source_reads_missing)

    @property
    def blocking_document_rate(self) -> float | None:
        return _ratio(self.blocking_documents, self.locators_scanned - self.source_reads_missing)

    @property
    def identity_present_rate(self) -> float | None:
        return _ratio(
            self.identity_present_documents,
            self.locators_scanned - self.source_reads_missing,
        )

    @property
    def finding_document_rate(self) -> float | None:
        return _ratio(self.finding_documents, self.locators_scanned - self.source_reads_missing)

    @property
    def finding_free_rate(self) -> float | None:
        return _ratio(self.clean_documents, self.locators_scanned - self.source_reads_missing)

    @property
    def identity_resolved_rate(self) -> float | None:
        counts = dict(self.identity_counts)
        return _ratio(counts.get(KoreanIdentityStatus.RESOLVED.value, 0), self.node_count)

    @property
    def findings_per_document(self) -> float | None:
        return _ratio(sum(count for _, count in self.finding_counts), self.locators_scanned)

    @property
    def bytes_per_second(self) -> float | None:
        return self.source_bytes / self.elapsed_seconds if self.elapsed_seconds else None

    def as_summary(self) -> dict[str, object]:
        """Return the compact operator-facing summary; no source text is copied."""

        return {
            "schema": "lawvm.kr.source_bench.v1",
            "rule_id": "kr.bench.observed_source_account.v1",
            "pattern": self.pattern,
            "built_at": self.built_at,
            "requested_limit": self.requested_limit,
            "locators_available": self.locators_available,
            "locators_scanned": self.locators_scanned,
            "source_bytes": self.source_bytes,
            "source_reads_missing": self.source_reads_missing,
            "valid_xml_documents": self.valid_xml_documents,
            "invalid_xml_documents": self.invalid_xml_documents,
            "identity_present_documents": self.identity_present_documents,
            "blocking_documents": self.blocking_documents,
            "finding_documents": self.finding_documents,
            "clean_documents": self.clean_documents,
            "node_count": self.node_count,
            "identity_counts": dict(self.identity_counts),
            "node_kind_counts": dict(self.node_kind_counts),
            "finding_counts": dict(self.finding_counts),
            "blocking_finding_counts": dict(self.blocking_finding_counts),
            "source_error_counts": dict(self.source_error_counts),
            "identity_field_counts": dict(self.identity_field_counts),
            "rates": {
                "source_read_rate": self.source_read_rate,
                "xml_valid_rate": self.xml_valid_rate,
                "blocking_document_rate": self.blocking_document_rate,
                "identity_present_rate": self.identity_present_rate,
                "finding_document_rate": self.finding_document_rate,
                "finding_free_rate": self.finding_free_rate,
                "identity_resolved_rate": self.identity_resolved_rate,
                "findings_per_document": self.findings_per_document,
            },
            "elapsed_seconds": self.elapsed_seconds,
            "bytes_per_second": self.bytes_per_second,
            "blocking": self.blocking,
            "continuation_required": self.continuation_required,
            "authority": "observed_source_witness_only",
            "replay_operations": 0,
        }

    def to_jsonable(self) -> dict[str, object]:
        return self.as_summary()


_SUCCESS_RECEIPT_STATUSES = frozenset({"stored", "cached", "complete", "skipped"})


def _json_text(payload: dict[str, object], key: str) -> str | None:
    value = payload.get(key)
    return value if isinstance(value, str) and value else None


def _json_nonnegative_int(payload: dict[str, object], key: str) -> int | None:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


@dataclass(frozen=True, slots=True)
class KoreanReceiptBenchMetrics:
    """Aggregate account for JSONL receipts emitted by the Korean mirror."""

    pattern: str
    built_at: str
    requested_limit: int | None
    locators_available: int
    locators_scanned: int
    source_chunks_missing: int
    receipt_lines: int
    valid_receipts: int
    malformed_receipts: int
    blocking_receipts: int
    receipt_bytes: int
    status_counts: tuple[tuple[str, int], ...]
    unit_counts: tuple[tuple[str, int], ...]
    status_code_counts: tuple[tuple[str, int], ...]
    malformed_reason_counts: tuple[tuple[str, int], ...]
    elapsed_seconds: float

    def __post_init__(self) -> None:
        if not self.pattern or not self.built_at:
            raise ValueError("KoreanReceiptBenchMetrics requires pattern and built_at")
        for field_name in (
            "locators_available",
            "locators_scanned",
            "source_chunks_missing",
            "receipt_lines",
            "valid_receipts",
            "malformed_receipts",
            "blocking_receipts",
            "receipt_bytes",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if self.requested_limit is not None and self.requested_limit < 0:
            raise ValueError("requested_limit must be non-negative or None")
        if self.locators_scanned > self.locators_available:
            raise ValueError("locators_scanned cannot exceed locators_available")
        if self.valid_receipts + self.malformed_receipts != self.receipt_lines:
            raise ValueError("receipt counters do not conserve receipt lines")
        if self.blocking_receipts > self.valid_receipts:
            raise ValueError("blocking receipts cannot exceed valid receipts")
        if self.source_chunks_missing > self.locators_scanned:
            raise ValueError("missing source chunks cannot exceed scanned locators")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must be non-negative")

    @property
    def blocking(self) -> bool:
        return (
            self.source_chunks_missing > 0
            or self.malformed_receipts > 0
            or self.blocking_receipts > 0
        )

    @property
    def continuation_required(self) -> bool:
        """Whether malformed, blocking, or non-success receipts remain."""

        return self.blocking or (self.non_success_rate or 0.0) > 0.0

    @property
    def parse_rate(self) -> float | None:
        return _ratio(self.valid_receipts, self.receipt_lines)

    @property
    def blocking_rate(self) -> float | None:
        return _ratio(self.blocking_receipts, self.valid_receipts)

    @property
    def non_success_rate(self) -> float | None:
        non_success = sum(
            count for status, count in self.status_counts if status not in _SUCCESS_RECEIPT_STATUSES
        )
        return _ratio(non_success, self.valid_receipts)

    def as_summary(self) -> dict[str, object]:
        return {
            "schema": "lawvm.kr.receipt_bench.v1",
            "rule_id": "kr.bench.mirror_receipt_account.v1",
            "pattern": self.pattern,
            "built_at": self.built_at,
            "requested_limit": self.requested_limit,
            "locators_available": self.locators_available,
            "locators_scanned": self.locators_scanned,
            "source_chunks_missing": self.source_chunks_missing,
            "receipt_lines": self.receipt_lines,
            "valid_receipts": self.valid_receipts,
            "malformed_receipts": self.malformed_receipts,
            "blocking_receipts": self.blocking_receipts,
            "receipt_bytes": self.receipt_bytes,
            "status_counts": dict(self.status_counts),
            "unit_counts": dict(self.unit_counts),
            "status_code_counts": dict(self.status_code_counts),
            "malformed_reason_counts": dict(self.malformed_reason_counts),
            "rates": {
                "parse_rate": self.parse_rate,
                "blocking_rate": self.blocking_rate,
                "non_success_rate": self.non_success_rate,
            },
            "elapsed_seconds": self.elapsed_seconds,
            "bytes_per_second": (
                self.receipt_bytes / self.elapsed_seconds if self.elapsed_seconds else None
            ),
            "blocking": self.blocking,
            "continuation_required": self.continuation_required,
            "authority": "acquisition_receipt_account_only",
            "replay_operations": 0,
        }

    def to_jsonable(self) -> dict[str, object]:
        return self.as_summary()


def build_korean_receipt_bench(
    archive: KoreanReceiptBenchArchive,
    *,
    pattern: str = "kr://runs/%/receipts/%.jsonl",
    max_locators: int | None = None,
    built_at: str | None = None,
) -> KoreanReceiptBenchMetrics:
    """Stream all mirror JSONL receipt chunks into typed aggregate counters."""

    if max_locators is not None and max_locators < 0:
        raise ValueError("max_locators must be non-negative or None")
    started = time.perf_counter()
    locators = sorted(str(locator) for locator in archive.locators(pattern))
    available = len(locators)
    if max_locators is not None:
        locators = locators[:max_locators]
    receipt_lines = 0
    source_chunks_missing = 0
    valid_receipts = 0
    malformed_receipts = 0
    blocking_receipts = 0
    receipt_bytes = 0
    status_counts: Counter[str] = Counter()
    unit_counts: Counter[str] = Counter()
    status_code_counts: Counter[str] = Counter()
    malformed_reason_counts: Counter[str] = Counter()
    for locator in locators:
        raw = archive.get(locator)
        if raw is None:
            source_chunks_missing += 1
            malformed_reason_counts["source_missing"] += 1
            continue
        receipt_bytes += len(raw)
        for line_number, line in enumerate(raw.splitlines(), start=1):
            receipt_lines += 1
            try:
                decoded = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                malformed_receipts += 1
                malformed_reason_counts["invalid_json"] += 1
                continue
            if not isinstance(decoded, dict):
                malformed_receipts += 1
                malformed_reason_counts["not_object"] += 1
                continue
            run_id = _json_text(decoded, "run_id")
            unit = _json_text(decoded, "unit")
            receipt_locator = _json_text(decoded, "locator")
            status = _json_text(decoded, "status")
            byte_count = _json_nonnegative_int(decoded, "bytes")
            blocking = decoded.get("blocking")
            if (
                run_id is None
                or unit is None
                or receipt_locator is None
                or status is None
                or byte_count is None
                or not isinstance(blocking, bool)
            ):
                malformed_receipts += 1
                malformed_reason_counts["required_field_invalid"] += 1
                continue
            del run_id, receipt_locator, line_number
            valid_receipts += 1
            status_counts[status] += 1
            unit_counts[unit] += 1
            if blocking:
                blocking_receipts += 1
            status_code = decoded.get("status_code")
            if isinstance(status_code, int) and not isinstance(status_code, bool):
                status_code_counts[str(status_code)] += 1
    elapsed = time.perf_counter() - started
    return KoreanReceiptBenchMetrics(
        pattern=pattern,
        built_at=built_at or datetime.now(UTC).isoformat(),
        requested_limit=max_locators,
        locators_available=available,
        locators_scanned=len(locators),
        source_chunks_missing=source_chunks_missing,
        receipt_lines=receipt_lines,
        valid_receipts=valid_receipts,
        malformed_receipts=malformed_receipts,
        blocking_receipts=blocking_receipts,
        receipt_bytes=receipt_bytes,
        status_counts=_sorted_counts(status_counts),
        unit_counts=_sorted_counts(unit_counts),
        status_code_counts=_sorted_counts(status_code_counts),
        malformed_reason_counts=_sorted_counts(malformed_reason_counts),
        elapsed_seconds=elapsed,
    )


def _field_presence(state: KoreanObservedState) -> Counter[str]:
    identity = state.identity
    if identity is None:
        return Counter()
    return Counter(
        field_name
        for field_name, value in (
            ("root_key", identity.root_key),
            ("law_id", identity.law_id),
            ("title", identity.title),
            ("law_type", identity.law_type),
            ("promulgation_date", identity.promulgation_date),
            ("promulgation_number", identity.promulgation_number),
            ("effective_date", identity.effective_date),
            ("amendment_kind", identity.amendment_kind),
        )
        if value
    )


def build_korean_source_bench(
    archive: KoreanSourceBenchArchive,
    *,
    pattern: str = "kr://legalize/cache/detail/%.xml",
    max_locators: int | None = None,
    built_at: str | None = None,
) -> KoreanSourceBenchMetrics:
    """Parse an explicit locator inventory and aggregate all source findings.

    Locators are sorted before an optional bound is applied.  A bound is thus
    reproducible and visible in the result; it never silently changes the
    denominator.  Each missing byte and every parser finding remains counted.
    """

    if max_locators is not None and max_locators < 0:
        raise ValueError("max_locators must be non-negative or None")
    started = time.perf_counter()
    locators = sorted(str(locator) for locator in archive.locators(pattern))
    available = len(locators)
    if max_locators is not None:
        locators = locators[:max_locators]

    source_bytes = 0
    source_reads_missing = 0
    valid_xml_documents = 0
    invalid_xml_documents = 0
    identity_present_documents = 0
    blocking_documents = 0
    finding_documents = 0
    clean_documents = 0
    node_count = 0
    identity_counts: Counter[str] = Counter()
    node_kind_counts: Counter[str] = Counter()
    finding_counts: Counter[str] = Counter()
    blocking_finding_counts: Counter[str] = Counter()
    source_error_counts: Counter[str] = Counter()
    identity_field_counts: Counter[str] = Counter()

    for locator in locators:
        raw = archive.get(locator)
        if raw is None:
            source_reads_missing += 1
            source_error_counts["kr.bench.source_missing"] += 1
            continue
        source_bytes += len(raw)
        state = parse_korean_law_xml(
            raw,
            source_locator=locator,
            mst=_mst_from_detail_locator(locator),
        )
        state_finding_codes = Counter(finding.code for finding in state.findings)
        finding_counts.update(state_finding_codes)
        blocking_finding_counts.update(
            finding.code for finding in state.findings if finding.blocking
        )
        if state.findings:
            finding_documents += 1
        else:
            clean_documents += 1
        if state.blocking:
            blocking_documents += 1
        if state.identity is not None:
            identity_present_documents += 1
            identity_field_counts.update(_field_presence(state))
        nodes = _walk_nodes(state)
        node_count += len(nodes)
        identity_counts.update(node.identity.status.value for node in nodes)
        node_kind_counts.update(node.kind.value for node in nodes)
        if any(code in state_finding_codes for code in ("kr.observe.xml_invalid", "kr.observe.root_not_law")):
            invalid_xml_documents += 1
            source_error_counts.update(
                code for code in state_finding_codes if code in {"kr.observe.xml_invalid", "kr.observe.root_not_law"}
            )
        else:
            valid_xml_documents += 1

    elapsed = time.perf_counter() - started
    return KoreanSourceBenchMetrics(
        pattern=pattern,
        built_at=built_at or datetime.now(UTC).isoformat(),
        requested_limit=max_locators,
        locators_available=available,
        locators_scanned=len(locators),
        source_bytes=source_bytes,
        source_reads_missing=source_reads_missing,
        valid_xml_documents=valid_xml_documents,
        invalid_xml_documents=invalid_xml_documents,
        identity_present_documents=identity_present_documents,
        blocking_documents=blocking_documents,
        finding_documents=finding_documents,
        clean_documents=clean_documents,
        node_count=node_count,
        identity_counts=_sorted_counts(identity_counts),
        node_kind_counts=_sorted_counts(node_kind_counts),
        finding_counts=_sorted_counts(finding_counts),
        blocking_finding_counts=_sorted_counts(blocking_finding_counts),
        source_error_counts=_sorted_counts(source_error_counts),
        identity_field_counts=_sorted_counts(identity_field_counts),
        elapsed_seconds=elapsed,
    )


def korean_source_bench_manifest_bytes(metrics: KoreanSourceBenchMetrics) -> bytes:
    """Serialize only aggregate evidence; source XML remains in the archive."""

    return json.dumps(
        metrics.to_jsonable(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def korean_receipt_bench_manifest_bytes(metrics: KoreanReceiptBenchMetrics) -> bytes:
    """Serialize aggregate acquisition receipts without copying receipt text."""

    return json.dumps(
        metrics.to_jsonable(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def main(args: Namespace) -> None:
    """CLI entry point for the source-account benchmark."""

    from farchive import Farchive

    db_path = Path(str(args.db))
    if not db_path.exists():
        print(f"error: Korean farchive does not exist: {db_path}", file=sys.stderr)
        raise SystemExit(2)
    max_locators_value = int(args.max_locators)
    mode = str(args.mode)
    pattern = str(args.pattern) or (
        "kr://legalize/cache/detail/%.xml"
        if mode == "source"
        else "kr://runs/%/receipts/%.jsonl"
    )
    raw_archive = Farchive(db_path, readonly=True)
    try:
        if mode == "source":
            metrics: KoreanSourceBenchMetrics | KoreanReceiptBenchMetrics = build_korean_source_bench(
                cast(KoreanSourceBenchArchive, raw_archive),
                pattern=pattern,
                max_locators=max_locators_value or None,
            )
        else:
            metrics = build_korean_receipt_bench(
                cast(KoreanReceiptBenchArchive, raw_archive),
                pattern=pattern,
                max_locators=max_locators_value or None,
            )
    finally:
        raw_archive.close()
    if bool(args.store_manifest):
        from farchive import Farchive as WritableFarchive

        run_id = str(args.run_id) or datetime.now(UTC).strftime("kr-source-bench-%Y%m%dT%H%M%SZ")
        if mode == "source":
            manifest_bytes = korean_source_bench_manifest_bytes(
                cast(KoreanSourceBenchMetrics, metrics)
            )
        else:
            manifest_bytes = korean_receipt_bench_manifest_bytes(
                cast(KoreanReceiptBenchMetrics, metrics)
            )
        writable = WritableFarchive(db_path, readonly=False)
        try:
            writable.store(
                f"kr://runs/{run_id}/korean-{mode}-bench.json",
                manifest_bytes,
                observed_at=datetime.now(UTC),
                storage_class="json",
                series_key=f"kr://runs/korean-{mode}-bench",
                metadata={
                    "schema": str(metrics.as_summary()["schema"]),
                    "pattern": metrics.pattern,
                    "run_id": run_id,
                    "authority": str(metrics.as_summary()["authority"]),
                },
            )
        finally:
            writable.close()
    if bool(args.json):
        print(json.dumps(metrics.to_jsonable(), ensure_ascii=False, sort_keys=True))
    else:
        for key, value in metrics.as_summary().items():
            print(f"{key}={value}")
        if mode == "source":
            source_metrics = cast(KoreanSourceBenchMetrics, metrics)
            top_findings = sorted(source_metrics.finding_counts, key=lambda item: (-item[1], item[0]))[:10]
            for code, count in top_findings:
                print(f"finding_top.{code}={count}")
    # A clean acquisition/source account has no residuals at all.  Blocking
    # remains separately reported, but a non-blocking residual is still a
    # continuation signal rather than a silent success.
    if metrics.continuation_required:
        raise SystemExit(1)


__all__ = [
    "KoreanSourceBenchArchive",
    "KoreanSourceBenchMetrics",
    "KoreanReceiptBenchArchive",
    "KoreanReceiptBenchMetrics",
    "build_korean_receipt_bench",
    "build_korean_source_bench",
    "korean_receipt_bench_manifest_bytes",
    "korean_source_bench_manifest_bytes",
    "main",
]
