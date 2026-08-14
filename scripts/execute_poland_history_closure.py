#!/usr/bin/env python3
"""Execute a bounded Polish ELI source-history closure from an Farchive.

The command reads archived detail metadata, plans only typed ELI requests for
absent relation targets, and uses the ordinary rate-limited acquirer to fetch
the bounded request batches back into the same archive.  It emits the complete
execution account as a separate JSON evidence artifact; source bytes and
residuals never acquire replay authority.

Example tiny validation run (keep the memory cap for large archives)::

    systemd-run --user --scope -p MemoryMax=24G \
      uv run python scripts/execute_poland_history_closure.py \
      --archive data/poland.farchive --out .tmp/poland-history.json \
      --category 'Akty zmienione' --max-rounds 1 \
      --max-requests-per-round 6
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
import sys

from farchive import Farchive

# ``jurisdiction_starter`` is repository-local and the installed package only
# exposes ``src``.  Keep this standalone script runnable from a checkout.
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.acquisition import (
    POLAND_DEFAULT_MIN_INTERVAL_SECONDS,
    POLAND_DEFAULT_RETRIES,
    POLAND_DEFAULT_TIMEOUT_SECONDS,
    POLAND_DEFAULT_WORKERS,
    PLAcquisitionConfig,
    PLPolandAcquirer,
)
from lawvm.poland.history import (
    execute_poland_history_closure_farchive,
    persist_poland_history_closure_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Execute bounded typed requests for absent Polish history targets."
    )
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--account-id", default="history-closure")
    parser.add_argument(
        "--category",
        action="append",
        dest="categories",
        help="restrict closure to one exact ELI relation category; repeatable",
    )
    parser.add_argument("--max-rounds", type=int, default=4)
    parser.add_argument(
        "--max-requests-per-round",
        type=int,
        default=None,
        help="bound each network batch; deferred requests remain in the account",
    )
    parser.add_argument("--workers", type=int, default=POLAND_DEFAULT_WORKERS)
    parser.add_argument(
        "--min-interval",
        type=float,
        default=POLAND_DEFAULT_MIN_INTERVAL_SECONDS,
    )
    parser.add_argument("--retries", type=int, default=POLAND_DEFAULT_RETRIES)
    parser.add_argument("--timeout", type=float, default=POLAND_DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--pretty", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = PLAcquisitionConfig(
        workers=args.workers,
        min_interval_seconds=args.min_interval,
        retries=args.retries,
        timeout_seconds=args.timeout,
        force_refresh=args.force_refresh,
    )
    report = execute_poland_history_closure_farchive(
        args.archive,
        fetcher=PLPolandAcquirer(args.archive, config=config),
        relation_categories=tuple(args.categories) if args.categories else None,
        max_rounds=args.max_rounds,
        max_requests_per_round=args.max_requests_per_round,
    )
    with Farchive(args.archive) as archive:
        archive_report_locator = persist_poland_history_closure_report(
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
                "rounds": len(report.rounds),
                "fetched_requests": report.fetched_request_count,
                "remaining_requests": len(report.remaining_requests),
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
