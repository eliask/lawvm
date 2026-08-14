#!/usr/bin/env python3
"""Run the bounded Polish amendment/target/temporal formula census."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lawvm.poland.amendment_census import census_poland_amendments_farchive


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, default=Path("data/poland.farchive"))
    parser.add_argument("--out-dir", type=Path, default=Path("/tmp/poland-amendment-census"))
    parser.add_argument("--max-publications", type=int, default=1000)
    parser.add_argument("--all", action="store_true", help="scan every archived detail publication")
    args = parser.parse_args()
    report = census_poland_amendments_farchive(
        args.archive,
        max_publications=None if args.all else args.max_publications,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "pl_amendment_formula_census.json").write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (args.out_dir / "pl_target_shape_census.json").write_text(
        json.dumps(
            {
                "schema": "lawvm.poland.target_shape_census.v1",
                "target_shape_counts": [
                    {"shape": key, "count": count}
                    for key, count in report.target_shape_counts
                ],
                "replay_authorized": False,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (args.out_dir / "pl_temporal_formula_census.json").write_text(
        json.dumps(
            {
                "schema": "lawvm.poland.temporal_formula_census.v1",
                "temporal_shape_counts": [
                    {"shape": key, "count": count}
                    for key, count in report.temporal_shape_counts
                ],
                "advanced_temporal_shape_counts": [
                    {"shape": key, "count": count}
                    for key, count in report.advanced_temporal_shape_counts
                ],
                "replay_authorized": False,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "publications_scanned": report.publications_scanned,
                "html_units_scanned": report.html_units_scanned,
                "observations": len(report.observations),
                "residuals": len(report.residuals),
                "out_dir": str(args.out_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
