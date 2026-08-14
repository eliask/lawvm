#!/usr/bin/env python3
"""Audit ELI relation reciprocity from a read-only Poland archive."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.relations import PLRelationAuditReport, audit_poland_farchive


def _summary(report: PLRelationAuditReport, out_path: Path) -> dict[str, object]:
    # Keep the terminal output bounded; the JSON artifact contains every row.
    return {
        "archive_path": report.archive_path,
        "total_detail_locators": report.total_detail_locators,
        "parsed_detail_locators": report.parsed_detail_locators,
        "relation_rows": len(report.rows),
        "residuals": len(report.residuals),
        "disposition_counts": dict(report.disposition_counts),
        "out": str(out_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out", type=Path, default=Path("/tmp/poland-relation-audit.json"))
    args = parser.parse_args()
    report = audit_poland_farchive(args.archive)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(_summary(report, args.out), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
