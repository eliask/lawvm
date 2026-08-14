#!/usr/bin/env python3
"""Plan phase-one acquisition for absent Polish source-history targets."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# ``jurisdiction_starter`` is repository-local and the installed package only
# exposes ``src``.  Keep this standalone script runnable from a checkout.
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.history import build_poland_history_closure_farchive


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Plan typed ELI requests for absent Polish relation targets."
    )
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--category",
        action="append",
        dest="categories",
        help="restrict the account to one exact ELI relation category; repeatable",
    )
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()

    report = build_poland_history_closure_farchive(
        args.archive,
        relation_categories=tuple(args.categories) if args.categories else None,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2 if args.pretty else None)
        + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "rows": len(report.rows),
                "requests": len(report.requests),
                "residuals": len(report.residuals),
                "out": str(args.out),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
