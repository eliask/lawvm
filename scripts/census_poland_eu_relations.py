#!/usr/bin/env python3
"""Write an evidence-only census of EU relations in a Poland Farchive."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.eu_relations import (
    PLEuRelationCensusReport,
    census_poland_eu_relations_farchive,
)


def _summary(report: PLEuRelationCensusReport, out_path: Path) -> dict[str, object]:
    return {
        "source_metadata_count": report.source_metadata_count,
        "relation_count": report.relation_count,
        "residuals": len(report.residuals),
        "category_counts": dict(report.category_counts),
        "identifier_kind_counts": dict(report.identifier_kind_counts),
        "date_presence_counts": dict(report.date_presence_counts),
        "out": str(out_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("/tmp/poland-eu-relation-census.json"),
    )
    args = parser.parse_args()
    report = census_poland_eu_relations_farchive(args.archive)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(_summary(report, args.out), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
