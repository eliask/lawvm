#!/usr/bin/env python3
"""Acquire bounded official Polish consolidated-checkpoint manifestations.

The command reads target-present checkpoint candidates from the archive,
plans only their exact notice HTML/PDF, structure, and T/U attachment lanes,
and fetches a bounded batch through the ordinary rate-limited ELI acquirer.
Every missing or failed lane remains in the evidence report; no checkpoint
bytes can repair replay.

Example tiny validation run::

    systemd-run --user --scope -p MemoryMax=24G \
      uv run python scripts/execute_poland_checkpoint_acquisition.py \
      --archive data/poland.farchive --out .tmp/poland-checkpoint.json \
      --notice DU/2016/1812 --target DU/2015/1265 \
      --max-requests 2 --workers 1 --min-interval 0.5 --pretty
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
import sys

from farchive import Farchive

_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.acquisition import (
    POLAND_DEFAULT_ARCHIVE,
    POLAND_DEFAULT_MIN_INTERVAL_SECONDS,
    POLAND_DEFAULT_RETRIES,
    POLAND_DEFAULT_TIMEOUT_SECONDS,
    POLAND_DEFAULT_WORKERS,
    PLAcquisitionConfig,
    PLPolandAcquirer,
)
from lawvm.poland.checkpoint_acquisition import (
    execute_poland_checkpoint_acquisition_farchive,
    persist_poland_checkpoint_acquisition_report,
)
from lawvm.poland.checkpoints import (
    PLCheckpointDisposition,
    PLConsolidatedCheckpointCandidate,
    index_poland_checkpoints_farchive,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--account-id", default="checkpoint-acquisition")
    parser.add_argument("--notice", help="exact checkpoint notice publication, e.g. DU/2016/1812")
    parser.add_argument("--target", help="exact consolidated target publication, required with --notice")
    parser.add_argument(
        "--max-candidates",
        type=int,
        default=None,
        help="bound selected candidates before request planning; remaining candidates stay unselected",
    )
    parser.add_argument(
        "--candidate-offset",
        type=int,
        default=0,
        help="skip this many sorted target-present candidates before applying --max-candidates",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help="bound one network batch; deferred request ids remain in the report",
    )
    parser.add_argument("--workers", type=int, default=POLAND_DEFAULT_WORKERS)
    parser.add_argument("--min-interval", type=float, default=POLAND_DEFAULT_MIN_INTERVAL_SECONDS)
    parser.add_argument("--retries", type=int, default=POLAND_DEFAULT_RETRIES)
    parser.add_argument("--timeout", type=float, default=POLAND_DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--pretty", action="store_true")
    return parser


def _select_candidates(args: argparse.Namespace) -> tuple[PLConsolidatedCheckpointCandidate, ...]:
    if (args.notice is None) != (args.target is None):
        raise SystemExit("--notice and --target must be supplied together")
    if args.max_candidates is not None and args.max_candidates < 1:
        raise SystemExit("--max-candidates must be positive")
    if args.candidate_offset < 0:
        raise SystemExit("--candidate-offset must be non-negative")
    index = index_poland_checkpoints_farchive(args.archive)
    candidates = tuple(
        candidate
        for candidate in index.candidates
        if candidate.disposition is PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE
    )
    if args.notice is not None:
        candidates = tuple(
            candidate
            for candidate in candidates
            if candidate.notice_publication_id == args.notice
            and candidate.target_publication_id == args.target
        )
        if len(candidates) != 1:
            raise SystemExit(
                f"expected one target-present checkpoint for {args.notice} -> {args.target}, "
                f"found {len(candidates)}"
            )
    elif args.candidate_offset or args.max_candidates is not None:
        start = args.candidate_offset
        stop = None if args.max_candidates is None else start + args.max_candidates
        candidates = candidates[start:stop]
    if not candidates:
        raise SystemExit("no target-present checkpoint candidates selected")
    return candidates


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_requests is not None and args.max_requests < 1:
        raise SystemExit("--max-requests must be positive")
    candidates = _select_candidates(args)
    config = PLAcquisitionConfig(
        workers=args.workers,
        min_interval_seconds=args.min_interval,
        retries=args.retries,
        timeout_seconds=args.timeout,
        force_refresh=args.force_refresh,
    )
    report = execute_poland_checkpoint_acquisition_farchive(
        args.archive,
        fetcher=PLPolandAcquirer(args.archive, config=config),
        candidates=candidates,
        max_requests=args.max_requests,
    )
    with Farchive(args.archive) as archive:
        archive_report_locator = persist_poland_checkpoint_acquisition_report(
            report,
            archive,
            account_id=args.account_id,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(
            report.to_jsonable(),
            ensure_ascii=False,
            indent=2 if args.pretty else None,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "disposition": report.disposition.value,
                "candidates": report.plan.candidate_count,
                "planned_requests": len(report.plan.requests),
                "already_present": len(report.plan.already_present),
                "attempted_requests": len(report.attempted_request_ids),
                "fetched_requests": len(report.fetched_request_ids),
                "failed_requests": len(report.failed_request_ids),
                "deferred_requests": len(report.deferred_request_ids),
                "residuals": len(report.residuals),
                "archive_report_locator": archive_report_locator,
                "out": str(args.out),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
