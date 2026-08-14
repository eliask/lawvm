#!/usr/bin/env python3
"""Rebuild a durable Poland source-account head from an existing archive."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Keep the standalone command able to import the repository-local starter
# scaffold used by the Poland package facade.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.source_account_rebuild import rebuild_poland_source_account_farchive


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--account-id", default="rebuild")
    args = parser.parse_args()
    report = rebuild_poland_source_account_farchive(args.archive, account_id=args.account_id)
    print(
        json.dumps(
            {
                "archive_path": report.archive_path,
                "expected_requests": report.expected_requests,
                "fetched_requests": report.fetched_requests,
                "missing_requests": report.missing_requests,
                "unknown_locators": report.unknown_locators,
                "account_status": report.account.head.status.value,
                "head_locator": report.head_locator,
                "manifest_locator": report.manifest_locator,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
