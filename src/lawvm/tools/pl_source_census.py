"""Importable source-census entry point for the Poland frontend.

The executable remains ``scripts/census_poland_sources.py`` for backwards
compatibility.  This module is the stable tool seam named by the Poland
blueprint and deliberately only writes evidence/projection rows.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.census import PLSourceCensusReport, census_poland_farchive


def write_source_census(report: PLSourceCensusReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pl_source_census_summary.json").write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (out_dir / "pl_source_manifestation_census.jsonl").open("w", encoding="utf-8") as handle:
        for row in report.rows:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")
    with (out_dir / "pl_html_pdf_correspondence.jsonl").open("w", encoding="utf-8") as handle:
        for row in report.correspondence:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")
    with (out_dir / "pl_source_residuals.jsonl").open("w", encoding="utf-8") as handle:
        for row in report.residuals:
            handle.write(json.dumps(row.to_jsonable(), ensure_ascii=False, sort_keys=True) + "\n")
    (out_dir / "pl_text_type_code_census.json").write_text(
        json.dumps(
            {
                "schema": "lawvm.poland.text_type_code_census.v1",
                "archive_path": report.archive_path,
                "counts": [{"raw_type_code": code, "count": count} for code, count in report.text_code_counts],
                "role_status": "opaque_until_adjudication",
                "replay_authorized": False,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--out-dir", type=Path, default=Path(".tmp/poland-census"))
    parser.add_argument("--sample-size", type=int, default=1000)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    report = census_poland_farchive(args.archive, sample_size=None if args.all else args.sample_size)
    write_source_census(report, args.out_dir)
    print(json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


__all__ = ["write_source_census", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
