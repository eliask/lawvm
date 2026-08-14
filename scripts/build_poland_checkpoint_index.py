#!/usr/bin/env python3
"""Index ELI-linked official consolidated-text checkpoint candidates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.checkpoints import PLCheckpointIndexReport, index_poland_checkpoints_farchive


def _summary(report: PLCheckpointIndexReport, out_path: Path) -> dict[str, object]:
    # Keep the terminal output bounded; the JSON artifact contains every row.
    return {
        "archive_path": report.archive_path,
        "total_detail_locators": report.total_detail_locators,
        "parsed_detail_locators": report.parsed_detail_locators,
        "checkpoint_candidates": len(report.candidates),
        "residuals": len(report.residuals),
        "disposition_counts": dict(report.disposition_counts),
        "out": str(out_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out", type=Path, default=Path("/tmp/poland-checkpoint-index.json"))
    args = parser.parse_args()
    report = index_poland_checkpoints_farchive(args.archive)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(_summary(report, args.out), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
