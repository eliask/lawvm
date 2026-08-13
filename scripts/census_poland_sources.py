#!/usr/bin/env python3
"""Build the read-only Poland source/manifestation census.

This command never changes the archive and never emits replay authority.  It
parses every exact ELI detail locator for total accounting, then reads detailed
manifestation bytes only for the deterministic selected sample.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.census import PLSourceCensusReport, census_poland_farchive


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _emit(report: PLSourceCensusReport, out_dir: Path) -> None:
    payload = report.to_jsonable()
    _write_json(out_dir / "pl_source_census_summary.json", payload)
    _write_jsonl(out_dir / "pl_source_manifestation_census.jsonl", [row.to_jsonable() for row in report.rows])
    _write_jsonl(out_dir / "pl_html_pdf_correspondence.jsonl", [row.to_jsonable() for row in report.correspondence])
    _write_jsonl(out_dir / "pl_text_manifestation_observations.jsonl", [row.to_jsonable() for row in report.text_observations])
    _write_jsonl(out_dir / "pl_source_residuals.jsonl", [row.to_jsonable() for row in report.residuals])
    _write_json(
        out_dir / "pl_text_type_code_census.json",
        {
            "schema": "lawvm.poland.text_type_code_census.v1",
            "archive_path": report.archive_path,
            "counts": [{"raw_type_code": code, "count": count} for code, count in report.text_code_counts],
            "role_status": "opaque_until_adjudication",
            "replay_authorized": False,
        },
    )


def _summary(report: PLSourceCensusReport, out_dir: Path) -> dict[str, object]:
    """Return a bounded CLI summary; detailed rows live in the output files."""

    return {
        "archive_path": report.archive_path,
        "total_detail_locators": report.total_detail_locators,
        "parsed_detail_locators": report.parsed_detail_locators,
        "selected_publications": len(report.selected_publications),
        "manifestation_rows": len(report.rows),
        "correspondence_rows": len(report.correspondence),
        "text_observations": len(report.text_observations),
        "residuals": len(report.residuals),
        "out_dir": str(out_dir),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out-dir", type=Path, default=Path(".tmp/poland-census"))
    parser.add_argument("--sample-size", type=int, default=1000)
    parser.add_argument("--all", action="store_true", help="read detailed manifestations for every parsed publication")
    args = parser.parse_args()
    if args.sample_size < 1 and not args.all:
        parser.error("--sample-size must be positive")
    report = census_poland_farchive(args.archive, sample_size=None if args.all else args.sample_size)
    _emit(report, args.out_dir)
    print(json.dumps(_summary(report, args.out_dir), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
