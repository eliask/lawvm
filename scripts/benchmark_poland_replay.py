#!/usr/bin/env python3
"""Measure the largest currently source-complete Poland replay subset.

This is a read-only qualification surface.  It selects only amendment edges
whose source has ELI structure/HTML/PDF and an archived official-journal
landing page, whose every declared ``Akty zmienione`` target has metadata, and
whose selected target has the same three ELI manifestations.  It then runs the
archive pilot in strict mode and retains every admission, lowering, replay,
and unexpected execution outcome.  The report is evidence; it never grants
replay authority.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Final, Protocol, cast

_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.archive_pilot import compile_poland_archive_pilot
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandMetadataParseError,
    parse_poland_act_metadata_bytes,
)
from lawvm.substrate.canonical_json import JsonValue


POLAND_REPLAY_BENCHMARK_SCHEMA: Final = "lawvm.poland.replay_benchmark.v1"
_DETAIL_PREFIX: Final = "https://api.sejm.gov.pl/eli/acts/"
_ELI_MANIFESTATIONS: Final = ("/struct", "/text.html", "/text.pdf")


class _ArchiveProtocol(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...

    def has(self, locator: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class PLReplayBenchmarkCandidate:
    source_work_id: str
    target_work_id: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
        }


@dataclass(frozen=True, slots=True)
class PLReplayBenchmarkRow:
    candidate: PLReplayBenchmarkCandidate
    disposition: str
    operation_count: int
    replay_step_count: int
    replay_applied_count: int
    lowering_residual_count: int
    replay_residual_count: int
    blocking_residual_count: int
    nonblocking_finding_count: int
    residual_rule_ids: tuple[str, ...]
    unexpected_error: str = ""

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "source_work_id": self.candidate.source_work_id,
            "target_work_id": self.candidate.target_work_id,
            "disposition": self.disposition,
            "operation_count": self.operation_count,
            "replay_step_count": self.replay_step_count,
            "replay_applied_count": self.replay_applied_count,
            "lowering_residual_count": self.lowering_residual_count,
            "replay_residual_count": self.replay_residual_count,
            "blocking_residual_count": self.blocking_residual_count,
            "nonblocking_finding_count": self.nonblocking_finding_count,
            "residual_rule_ids": list(self.residual_rule_ids),
            "unexpected_error": self.unexpected_error,
            "replay_authorized": False,
        }


def _is_detail_locator(locator: str) -> bool:
    return (
        locator.startswith(_DETAIL_PREFIX)
        and locator.count("/") == 7
        and not locator.endswith(_ELI_MANIFESTATIONS)
    )


def _metadata_by_id(archive: _ArchiveProtocol) -> dict[str, PolandActMetadata]:
    metadata_by_id: dict[str, PolandActMetadata] = {}
    for locator in archive.locators(_DETAIL_PREFIX + "%/%"):
        if not _is_detail_locator(locator):
            continue
        payload = archive.get(locator)
        if payload is None:
            continue
        try:
            metadata = parse_poland_act_metadata_bytes(payload)
        except PolandMetadataParseError:
            # This is a bounded qualification selector.  The authoritative
            # relation audit retains parse failures separately; no malformed
            # metadata is admitted into the replayable subset.  The parser's
            # typed residual is deliberately not converted into a guessed row.
            continue
        metadata_by_id[metadata.act_id.canonical] = metadata
    return metadata_by_id


def _has_manifestations(archive: _ArchiveProtocol, work_id: str) -> bool:
    base = _DETAIL_PREFIX + work_id
    return all(archive.has(base + suffix) for suffix in _ELI_MANIFESTATIONS)


def select_replay_benchmark_candidates(
    archive: _ArchiveProtocol,
) -> tuple[PLReplayBenchmarkCandidate, ...]:
    """Select a closed, source-complete amendment-edge population."""

    metadata_by_id = _metadata_by_id(archive)
    candidates: list[PLReplayBenchmarkCandidate] = []
    for source_work_id in sorted(metadata_by_id):
        metadata = metadata_by_id[source_work_id]
        target_ids = tuple(
            reference.target_id
            for reference in metadata.references
            if reference.category == "Akty zmienione"
        )
        if not target_ids or any(target_id not in metadata_by_id for target_id in target_ids):
            continue
        if not _has_manifestations(archive, source_work_id):
            continue
        if not archive.has(f"https://dziennikustaw.gov.pl/{source_work_id}"):
            continue
        for target_work_id in sorted(set(target_ids)):
            if _has_manifestations(archive, target_work_id):
                candidates.append(
                    PLReplayBenchmarkCandidate(source_work_id, target_work_id)
                )
    return tuple(candidates)


def _run_candidate(
    archive: _ArchiveProtocol,
    candidate: PLReplayBenchmarkCandidate,
) -> PLReplayBenchmarkRow:
    try:
        report = compile_poland_archive_pilot(
            archive,
            source_work_id=candidate.source_work_id,
            target_work_id=candidate.target_work_id,
            strict=True,
        )
    except Exception as exc:  # qualification evidence; never hide the crash
        return PLReplayBenchmarkRow(
            candidate=candidate,
            disposition="unhandled",
            operation_count=0,
            replay_step_count=0,
            replay_applied_count=0,
            lowering_residual_count=0,
            replay_residual_count=0,
            blocking_residual_count=0,
            nonblocking_finding_count=0,
            residual_rule_ids=("POLAND.BENCHMARK.UNHANDLED_EXCEPTION",),
            unexpected_error=f"{type(exc).__name__}: {exc}"[:400],
        )
    compilation = report.compilation
    return PLReplayBenchmarkRow(
        candidate=candidate,
        disposition=report.disposition.value,
        operation_count=report.operation_count,
        replay_step_count=0 if compilation is None else len(compilation.replay.steps),
        replay_applied_count=report.replay_applied_count,
        lowering_residual_count=(
            0 if compilation is None else len(compilation.lowered.residuals)
        ),
        replay_residual_count=(
            0 if compilation is None else len(compilation.replay.residuals)
        ),
        blocking_residual_count=sum(item.blocking for item in report.residuals),
        nonblocking_finding_count=sum(not item.blocking for item in report.residuals),
        residual_rule_ids=tuple(sorted({item.rule_id for item in report.residuals})),
    )


def benchmark_poland_replay(
    archive: _ArchiveProtocol,
    *,
    max_candidates: int | None = None,
) -> dict[str, JsonValue]:
    candidates = select_replay_benchmark_candidates(archive)
    selected = candidates if max_candidates is None else candidates[:max_candidates]
    rows = tuple(_run_candidate(archive, candidate) for candidate in selected)
    dispositions = Counter(row.disposition for row in rows)
    rule_counts: Counter[str] = Counter()
    for row in rows:
        rule_counts.update(row.residual_rule_ids)
    replay_steps = sum(row.replay_step_count for row in rows)
    replay_residuals = sum(row.replay_residual_count for row in rows)
    operations = sum(row.operation_count for row in rows)
    applied = sum(row.replay_applied_count for row in rows)
    compiled_rows = tuple(row for row in rows if row.disposition == "compiled")
    compiled_steps = sum(row.replay_step_count for row in compiled_rows)
    compiled_residuals = sum(row.replay_residual_count for row in compiled_rows)
    compiled_operations = sum(row.operation_count for row in compiled_rows)
    compiled_applied = sum(row.replay_applied_count for row in compiled_rows)
    def _rate(numerator: int, denominator: int) -> str | None:
        if not denominator:
            return None
        return f"{numerator / denominator:.6f}"

    return {
        "schema": POLAND_REPLAY_BENCHMARK_SCHEMA,
        "candidate_pairs": len(candidates),
        "selected_pairs": len(selected),
        "unique_selected_sources": len({row.candidate.source_work_id for row in rows}),
        "disposition_counts": dict(sorted(dispositions.items())),
        "operation_count": operations,
        "replay_step_count": replay_steps,
        "replay_applied_count": applied,
        "lowering_residual_count": sum(row.lowering_residual_count for row in rows),
        "replay_residual_count": replay_residuals,
        "blocking_residual_count": sum(row.blocking_residual_count for row in rows),
        "nonblocking_finding_count": sum(
            row.nonblocking_finding_count for row in rows
        ),
        "replay_error_rate": _rate(replay_residuals, replay_steps),
        # The aggregate operation/replay rates include partial rows whose
        # source or historical chain is explicitly incomplete.  Keep those
        # rates for accounting, but expose the strict admitted subset as the
        # qualification metric used when claiming a zero-error vertical.
        "compiled_pair_count": len(compiled_rows),
        "compiled_replay_step_count": compiled_steps,
        "compiled_replay_residual_count": compiled_residuals,
        "compiled_replay_error_rate": _rate(compiled_residuals, compiled_steps),
        "compiled_operation_rejection_rate": _rate(
            compiled_operations - compiled_applied,
            compiled_operations,
        ),
        "operation_rejection_rate": _rate(operations - applied, operations),
        "rule_counts": dict(rule_counts.most_common()),
        "rows": [row.to_jsonable() for row in rows],
        "replay_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-candidates", type=int, default=None)
    args = parser.parse_args()
    from farchive import Farchive

    with Farchive(args.archive, readonly=True) as archive:
        report = benchmark_poland_replay(
            cast(_ArchiveProtocol, archive),
            max_candidates=args.max_candidates,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary = {key: value for key, value in report.items() if key != "rows"}
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
