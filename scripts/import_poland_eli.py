#!/usr/bin/env python3
"""Acquire Polish ELI/publication source bytes into an immutable Farchive.

This command is intentionally source-plane only.  It never parses Polish
amendment language or invokes replay.  A bounded run is useful for validating
the complete request graph before a long DU crawl:

    uv run python scripts/import_poland_eli.py \
      --year-from 2020 --year-to 2020 --max-publications 1

The default archive is ``data/poland.farchive``.  Use a separate account id
for each deliberate run; Farchive retains new observations behind an existing
locator instead of overwriting prior bytes.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

# ``jurisdiction_starter`` is a repository-local evidence scaffold rather than
# an installed package.  Keep this standalone script runnable from a checkout
# while the acquisition modules themselves remain importable from ``src``.
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.acquisition import (
    POLAND_DEFAULT_ARCHIVE,
    POLAND_DEFAULT_MIN_INTERVAL_SECONDS,
    POLAND_DEFAULT_RETRIES,
    POLAND_DEFAULT_TIMEOUT_SECONDS,
    POLAND_DEFAULT_WORKERS,
    POLAND_USER_AGENT,
    PLAcquisitionConfig,
    PLPolandAcquirer,
)
from lawvm.poland.identifiers import PLPublicationRef


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Acquire Polish ELI and official-journal source manifestations into Farchive."
    )
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--publisher", default="DU", help="journal publisher code (default: DU)")
    parser.add_argument("--year-from", type=int, default=None)
    parser.add_argument("--year-to", type=int, default=None)
    parser.add_argument("--max-publications", type=int, default=None)
    parser.add_argument(
        "--publication",
        dest="publications",
        action="append",
        default=None,
        help="explicit ELI publication identity such as DU/2007/399 (repeatable)",
    )
    parser.add_argument("--account-id", default=None)
    parser.add_argument("--workers", type=int, default=POLAND_DEFAULT_WORKERS)
    parser.add_argument("--min-interval", type=float, default=POLAND_DEFAULT_MIN_INTERVAL_SECONDS)
    parser.add_argument("--retries", type=int, default=POLAND_DEFAULT_RETRIES)
    parser.add_argument("--timeout", type=float, default=POLAND_DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--user-agent", default=None)
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--pretty", action="store_true", help="indent the JSON report")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.publisher:
        raise SystemExit("--publisher is required")
    if args.publications:
        parsed_publications = tuple(PLPublicationRef.parse(value) for value in args.publications)
        if any(publication.publisher != args.publisher for publication in parsed_publications):
            raise SystemExit("--publication publisher must match --publisher")
        if (args.year_from is None) != (args.year_to is None):
            raise SystemExit("--year-from and --year-to must be supplied together")
        years = (
            tuple(sorted({publication.year for publication in parsed_publications}))
            if args.year_from is None
            else range(args.year_from, args.year_to + 1)
        )
    else:
        year_from = 2012 if args.year_from is None else args.year_from
        year_to = datetime.now(timezone.utc).year if args.year_to is None else args.year_to
        if year_from > year_to:
            raise SystemExit("--year-from must not exceed --year-to")
        years = range(year_from, year_to + 1)
    config = PLAcquisitionConfig(
        workers=args.workers,
        min_interval_seconds=args.min_interval,
        retries=args.retries,
        timeout_seconds=args.timeout,
        user_agent=args.user_agent or POLAND_USER_AGENT,
        force_refresh=args.force_refresh,
    )
    report = PLPolandAcquirer(args.archive, config=config).acquire(
        publisher=args.publisher,
        years=years,
        max_publications=args.max_publications,
        publication_ids=args.publications,
        account_id=args.account_id,
    )
    print(
        json.dumps(
            report.to_jsonable(),
            ensure_ascii=False,
            sort_keys=True,
            indent=2 if args.pretty else None,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
