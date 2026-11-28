#!/usr/bin/env python3
"""Plan phase-one acquisition for absent Polish source-history targets."""

import argparse
import json
from pathlib import Path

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
